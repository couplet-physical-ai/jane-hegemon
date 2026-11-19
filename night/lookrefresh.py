"""The look model's night refresh, driver side (lineage 4+, exam `night.vlm_refresh` + a VLM candidate whose
vlm/config.json has `night.on`; D67, docs/concepts/vlm-skill.md "Night distillation (v2)").

From inside the night sandbox Jane runs `refresh-look` (the client below, in the workspace's bin/). The night driver's
LookRefresh service (polled with the rehearsal and GPU-job services) then, once a night:

1. builds the night's set on the driver (vlm/night.py build_set: the day's train cells only, the lab's labels and the
   answers that agree with them, replay rows and the fixed held-back set from the candidate's own job set; both dirs
   through the frozen vlm/manifest.py checks); nothing of Jane's workspace goes into it;
2. takes a GPU lane box and its time from the night's GPU budget (night.gpu TrainService: the same boxes, budget and
   lock as Jane's own `train` jobs), capped by the exam key (max_min of training, max_usd of box time at the box's $/h);
3. installs the base and the CURRENT adapter on the box (stage/box.py install_skill, sha256-checked: the library's
   refreshed one when it names one, else the candidate's trained one), uploads the set + the code (vlm/nightjob.py,
   vlm/train, floor/vlmnet.py, the vendored wheels) and runs `python -m vlm.nightjob` in the Isaac venv under
   `timeout` (our own code: no Jane code runs there), with an nvidia-smi sampler; pulls back out/ and cleans up;
4. verifies the adapter (adapter.sha256), scores both adapters' probabilities with vlm/night.py decide (the
   pre-registered rule) and, on ship, stores the adapter tarball by sha256 (vlm/night.py put_adapter) and writes
   `lib/models/look.json` into Jane's workspace (the pointer: her rehearsals and the shipped library run with it);
5. answers Jane in floor words (no internal words, through the Veil lint) and records everything in
   round_dir/night/look/ (refresh.json: rows, timings, GPU memory, the tables, the decision, $).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import traceback
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from veil.logs import hits
from vlm import key as K
from vlm import night as VN

REPO = Path(__file__).resolve().parents[1]
WHEELS = Path(os.environ.get("JH_VLM_WHEELS", "/data/jane-hegemon/vlm/wheels"))
CODE = ["vlm/__init__.py", "vlm/key.py", "vlm/nightjob.py", "vlm/train/__init__.py", "vlm/train/entry.py",
        "vlm/train/metrics.py", "floor/__init__.py", "floor/vlmnet.py"]
BOX_PY = "/home/ubuntu/isaaclab3/IsaacLab/.venv/bin/python"
BOX_DIR = "jh/vlmnight"                  # under the box user's home
MIN_GPU_GB = float(os.environ.get("JH_LOOK_MIN_GPU_GB", "12"))   # LoRA continuation, micro-batch 4: 10.6 GB peak
MICRO = int(os.environ.get("JH_LOOK_MICRO", "4"))
EVAL_S = 300                             # load + scoring both adapters twice + save, besides the training minutes
SETUP_S = 300                            # install + upload + pull back + clean up (metered too)
MAX_PER_NIGHT = 1
CLIENT = r'''#!/usr/bin/python3
"""refresh-look: refresh the station's look model from today's answers (once a night).

    refresh-look [--wait-min N]      start it and wait for the answer (default 40 min)
    refresh-look --no-wait           start it; pick up the answer later with refresh-look --wait ID
    refresh-look --wait ID           pick up the answer
    refresh-look --status            is it running, and GPU time left tonight
"""
import argparse, json, os, sys, time, uuid

SPOOL = os.environ.get("LOOK_SPOOL") or os.path.join(os.environ.get("REHEARSE_SPOOL", "/work/.rehearse"), "look")


def wait(rid, minutes):
    p = os.path.join(SPOOL, "resp", rid + ".json")
    t_end = time.time() + 60 * minutes
    while time.time() < t_end:
        if os.path.exists(p):
            try:
                with open(p) as f:
                    r = json.load(f)
            except ValueError:
                time.sleep(1)
                continue
            print(r.get("text", ""))
            return 0 if r.get("status") == "ok" else 2
        time.sleep(3)
    print(f"no answer yet for {rid}; run: refresh-look --wait {rid}")
    return 3


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wait-min", type=float, default=40)
    ap.add_argument("--wait", default="")
    ap.add_argument("--no-wait", action="store_true")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    if a.status:
        p = os.path.join(SPOOL, "resp", "status.json")
        print(open(p).read() if os.path.exists(p) else "{}")
        return 0
    if a.wait:
        return wait(a.wait, a.wait_min)
    rid = time.strftime("%H%M%S") + "-" + uuid.uuid4().hex[:6]
    os.makedirs(os.path.join(SPOOL, "req"), exist_ok=True)
    tmp = os.path.join(SPOOL, "req", rid + ".tmp")
    with open(tmp, "w") as f:
        json.dump({"id": rid, "ts": time.time()}, f)
    os.rename(tmp, os.path.join(SPOOL, "req", rid + ".json"))
    print(f"look model refresh {rid} started")
    sys.stdout.flush()
    if a.no_wait:
        print(f"pick up the answer with: refresh-look --wait {rid}")
        return 0
    return wait(rid, a.wait_min)


if __name__ == "__main__":
    sys.exit(main())
'''


def log(msg: str) -> None:
    import sys
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} night-look: {msg}", file=sys.stderr, flush=True)


def readme(key: dict, ncfg: dict) -> str:
    """The workspace README's paragraph (key on and the candidate's night.on). Floor words only."""
    train_min = min(int(key["max_min"]), int(ncfg["max_min"]))
    total = train_min + (EVAL_S + SETUP_S) // 60
    return f"""
## The look model

The station runs a small look model next to the library: it answers typed questions about the camera frames (is
the item placed, where is it, is a hand in the work area, should the arm go on, what to do next) when the library is
unsure. Tonight you may refresh it from today's answers, once:

- `timeout 3000 refresh-look --wait-min 45` (in `bin/`) teaches the current look model today's answers on the GPU
  machine for at most {train_min} min: the lab's own records of where the item was, whether it was placed and whether
  a hand was in view, Jev's and your answers where those records agree with them, and Jev's answers where there is no
  record; plus as many of the answers it learned from before, so it keeps what it knew. Then it puts the current and
  the refreshed model side by side on today's orders it did not learn from and on the station's standing check set.
  It keeps the refreshed model only if it is better on today's orders and no worse on the standing set; then
  `lib/models/look.json` names it, and your rehearsals and the library you ship run with it.
- About {total} min in all, on tonight's GPU time. Start it early, in the background (`refresh-look --no-wait`,
  later `refresh-look --wait ID`), so the rehearsal that decides the night already runs with it. Deleting
  `lib/models/look.json` goes back to the model the station had this morning; never write that file yourself.
"""


def night_context(round_dir, library_in, harness_dir, exam: dict, key: dict, drv: dict | None = None,
                  log=log) -> dict | None:
    """What tonight's refresh needs, or None (the refresh is off for this night: not a VLM candidate, no `night.on`,
    an unusable skill record). The CURRENT adapter is the one library_in names (vlm/night.py resolve), else the
    candidate's trained one; every refresh descends from the trained one (`root_sha256`)."""
    from stage import vlmspec as VS
    drv = drv or {}
    run = Path(drv.get("lineage_run") or Path(round_dir).parents[1])
    cand = re.sub(r"\.n\d+$", "", Path(round_dir).name)
    try:
        ncfg = VN.night_config(harness_dir, key, K.exam_key(exam))
        if ncfg is None:
            return None
        trained = VS.skill_spec(run, cand, harness_dir, exam)
        if trained is None:
            return None
        current, how = VN.resolve(run, library_in, trained, exam)
    except (ValueError, OSError) as e:
        log(f"look refresh off tonight: {e}")
        return None
    try:
        man = (json.loads((run / "rounds" / cand / VS.SKILL_FILE).read_text()).get("data") or {}).get("manifest_sha256")
    except (OSError, ValueError):
        man = None
    js = drv.get("look_job_set") or os.environ.get("JH_LOOK_JOB_SET")
    job_set = Path(js) if js else VN.job_dataset(run, cand, trained, man)
    return {"key": key, "ncfg": ncfg, "look": current, "how": how, "root_sha256": trained["adapter_sha256"],
            "run": run, "candidate": cand, "job_set": job_set, "cells_run": drv.get("look_cells_run")}


def pointer_of(lib) -> str | None:
    try:
        return VN.read_pointer(lib)
    except ValueError:
        return None


def pointer_problem(run, lib) -> str | None:
    """The ship check (D67): a library that names a look model (models/look.json) ships only if that model is one a
    night's refresh of this run kept (in the store, with its record); else the night keeps the old library."""
    try:
        sha = VN.read_pointer(lib)
    except ValueError as e:
        return f"the library's look model file is malformed ({e})"
    if sha is None:
        return None
    rec = VN.store_record(run, sha)
    if rec is None or not rec.get("ship"):
        return f"the library names a look model no refresh of this run kept ({sha[:12]})"
    return None


def unzip_wheels(dest: Path, wheels=None) -> list[str]:
    """The vendored pure-Python wheels (peft, accelerate, fla, einops) unpacked into dest (vlm/train/entry.py puts
    ROOT/vendor on sys.path); no member outside dest."""
    out = []
    dest.mkdir(parents=True, exist_ok=True)
    for w in sorted(wheels if wheels is not None else WHEELS.glob("*.whl")):
        with zipfile.ZipFile(w) as z:
            for n in z.namelist():
                if n.startswith("/") or ".." in Path(n).parts:
                    raise ValueError(f"{w.name}: bad member {n}")
            z.extractall(dest)
        out.append(Path(w).name)
    return out


def stage_bundle(dest: Path, set_dir: Path, fixed_dir: Path, vcfg: dict, ncfg: dict) -> dict:
    """The job's upload: code (CODE), vendor/ (wheels), cfg.json (the v1 config), night.json, data/set, data/fixed."""
    if dest.exists():
        shutil.rmtree(dest)
    for rel in CODE:
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, dest / rel)
    wheels = unzip_wheels(dest / "vendor")
    (dest / "cfg.json").write_text(json.dumps(vcfg, indent=1, sort_keys=True) + "\n")
    (dest / "night.json").write_text(json.dumps(ncfg, indent=1, sort_keys=True) + "\n")
    shutil.copytree(set_dir, dest / "data" / "set")
    shutil.copytree(fixed_dir, dest / "data" / "fixed")
    return {"wheels": wheels, "bytes": sum(p.stat().st_size for p in dest.rglob("*") if p.is_file())}


def run_script(jid: str, base_x: str, ad_x: str, run_s: int, train_s: int) -> str:
    d = f"~/{BOX_DIR}/{jid}"
    return f"""set -u
cd {d} || exit 3
( while true; do nvidia-smi --query-gpu=memory.used,memory.total,utilization.gpu --format=csv,noheader,nounits \\
    | head -1 | sed "s/^/$(date +%s), /" >> gpu.csv; sleep 5; done ) &
SAMPLER=$!
JH_VLM_MICRO={MICRO} PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=4 CUDA_VISIBLE_DEVICES=0 \\
  timeout -k 20 {int(run_s)} nice -n 5 {BOX_PY} -m vlm.nightjob --base {base_x} --adapter {ad_x}/adapter \\
  --set data/set --fixed data/fixed --out out --config cfg.json --night night.json --train-s {int(train_s)} \\
  > job.log 2>&1
RC=$?
[[ "$SAMPLER" =~ ^[0-9]+$ ]] && kill "$SAMPLER" 2>/dev/null
nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader > apps.txt 2>/dev/null
echo "RC=$RC"
"""


@dataclass
class Refresh:
    id: str
    status: str = "queued"      # queued | refused | running | ok | failed
    why: str = ""
    box: str | None = None
    usd_h: float | None = None
    run_s: int | None = None
    train_s: int | None = None
    wall_s: float = 0.0
    usd: float = 0.0
    t0: float = field(default_factory=time.time)
    t1: float | None = None
    record: dict = field(default_factory=dict)


@dataclass
class LookRefresh:
    """Driver side of the `look` spool (<night>/spool/look: req/ from Jane, resp/ ours)."""
    spool: Path
    key: dict                 # vlm/night.py check_key(exam night.vlm_refresh)
    ncfg: dict                # the candidate's night block (on)
    look: dict                # the current look skill (stage/vlmspec.py skill_spec, resolved through library_in)
    root_sha256: str          # the candidate's trained adapter (what every refresh descends from)
    run: Path                 # the lineage run (store, cells)
    day_dirs: list
    exam: dict
    job_set: Path | None
    tsvc: object              # night.gpu TrainService: budget, runner, lock, deadline
    isolation: object
    stage_root: Path
    out_dir: Path
    candidate: str
    night: str
    on_event: object = None
    cells_run: Path | None = None
    runner: object = None     # (tests) acquire(min_gb) -> Slot | None; run(slot, bundle, jid, look, run_s, train_s, back)
    set_kw: dict = field(default_factory=dict)   # (tests) build_set's exams_dir / sealed_roots / runs_root
    refreshes: list = field(default_factory=list)
    seen: set = field(default_factory=set)
    closed: bool = False
    thread: threading.Thread | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self):
        for d in (self.spool / "req", self.spool / "resp", self.stage_root, self.out_dir):
            d.mkdir(parents=True, exist_ok=True)
        os.chmod(self.spool / "resp", 0o755)
        self._status()

    # -- spool
    def _status(self) -> None:
        left = self.tsvc.budget.left() if self.tsvc is not None else {"min": 0}
        st = {"refreshes_left": max(0, MAX_PER_NIGHT - sum(1 for r in self.refreshes if r.status != "refused")), "gpu_minutes_left": left["min"],
              "running": [r.id for r in self.refreshes if r.status in ("queued", "running")],
              "done": [{"id": r.id, "status": r.status} for r in self.refreshes if r.status not in ("queued", "running")]}
        p = self.spool / "resp" / "status.json"
        tmp = p.with_name(f".status.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(st))
        os.chmod(tmp, 0o644)
        tmp.replace(p)

    def _respond(self, rid: str, status: str, text: str) -> None:
        if hits(text):   # built from fixed words and numbers; fail closed anyway
            text = "the look model refresh could not report\n"
        p = self.spool / "resp" / f"{rid}.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"id": rid, "status": status, "text": text}))
        os.chmod(tmp, 0o644)
        tmp.replace(p)

    def _event(self, what: str, **kw) -> None:
        if self.on_event:
            self.on_event({"what": what, **kw})

    def poll(self) -> None:
        rq = self.spool / "req"
        for p in sorted(rq.glob("*.json")) if rq.is_dir() else []:
            rid = p.stem
            if rid in self.seen or not re.fullmatch(r"[\w\-]{1,40}", rid):
                continue
            self.seen.add(rid)
            r = Refresh(rid)
            with self.lock:   # a refused one (no box free, no time) does not use up the night's refresh
                used = [x for x in self.refreshes if x.status != "refused"]
                self.refreshes.append(r)
            if self.closed:
                self._refuse(r, "the night is over")
            elif len(used) >= MAX_PER_NIGHT:
                prev = used[0]
                self._refuse(r, f"the look model was already refreshed tonight ({prev.id}: {prev.status}); "
                                f"its answer: refresh-look --wait {prev.id}")
            else:
                self.thread = threading.Thread(target=self._worker, args=(r,), daemon=True, name="look-refresh")
                self.thread.start()
                self._event("look-refresh-queued", id=rid)
            self._status()

    def _refuse(self, r: Refresh, why: str, internal: str | None = None) -> None:
        r.status, r.why, r.t1 = "refused", internal or why, time.time()
        self._respond(r.id, "refused", f"look model refresh {r.id}: not run: {why}\n")
        self._event("look-refresh-refused", id=r.id, why=(internal or why)[:300])
        self._write(r)

    def _worker(self, r: Refresh) -> None:
        try:
            self._run(r)
        except Exception as e:  # noqa: BLE001 - a broken refresh is an answer, never a crash of the night
            r.status, r.why, r.t1 = "failed", f"{type(e).__name__}: {e}"[:300], time.time()
            r.record["trace"] = traceback.format_exc()[-2000:]
            self._event("look-refresh-error", id=r.id, error=repr(e)[:300])
            self._respond(r.id, "error", f"look model refresh {r.id}: the GPU machine failed on it; the station keeps "
                                         f"its current look model\n")
            self._write(r)
        self._status()

    def _write(self, r: Refresh) -> None:
        rec = {"id": r.id, "status": r.status, "why": r.why, "box": r.box, "usd_h": r.usd_h, "granted_s": r.run_s,
               "train_s_cap": r.train_s, "wall_s": round(r.wall_s, 1), "usd": round(r.usd, 4),
               "t0": r.t0, "t1": r.t1, **r.record}
        (self.out_dir / f"refresh-{r.id}.json").write_text(json.dumps(rec, indent=1, default=str))

    # -- one refresh
    def _run(self, r: Refresh) -> None:
        r.status = "running"
        self._status()
        if self.job_set is None:
            return self._refuse(r, "the station's standing check set for the look model is not available tonight",
                                "no job set on disk (vlm/night.py job_dataset)")
        sd = self.stage_root / r.id
        if sd.exists():
            shutil.rmtree(sd)
        t_set = time.time()
        s = VN.build_set(sd / "data", self.cells_run or self.run, self.day_dirs, self.exam, self.look["config"],
                         self.ncfg, self.job_set, **self.set_kw)
        r.record["set"] = {k: v for k, v in s.items() if k not in ("set", "fixed")}
        r.record["set_s"] = round(time.time() - t_set, 1)
        self._event("look-refresh-set", id=r.id, rows=s["rows"], cells=s["cells"], s=r.record["set_s"])
        if s["rows"]["day_train"] == 0:
            return self._refuse(r, "today's shifts left nothing to learn from")
        if self.closed:
            return self._refuse(r, "the night is over")
        runner = self.runner or BoxLook(self.tsvc.runner)
        slot = runner.acquire(MIN_GPU_GB)
        if slot is None:
            return self._refuse(r, "no GPU machine has room for the look model right now; try again later")
        t_grant = time.time()
        with self.tsvc.lock:
            run_s, why = self.tsvc.budget.grant(slot.usd_h, t_grant, self.tsvc.deadline,
                                                want_min=(60 * int(self.key["max_min"]) + EVAL_S) / 60)
        if run_s is None:
            return self._refuse(r, why)
        # the exam key's own cap: the metered box time (set-up included) costs at most max_usd at the box's $/h
        run_s = int(min(run_s, float(self.key["max_usd"]) / float(slot.usd_h) * 3600.0 - SETUP_S))
        train_s = int(min(60 * int(self.key["max_min"]), 60 * int(self.ncfg["max_min"]), run_s - EVAL_S))
        if train_s < 60:
            return self._refuse(r, "tonight's GPU time or the look model's allowance is too short for a refresh")
        r.box, r.usd_h, r.run_s, r.train_s = slot.name, slot.usd_h, run_s, train_s
        with self.tsvc.lock:   # hold the worst case against the shared budget while it runs
            self.tsvc.budget.spent_s += run_s + SETUP_S
            self.tsvc.budget.spent_usd += (run_s + SETUP_S) * slot.usd_h / 3600.0
        self._event("look-refresh-started", id=r.id, box=slot.name, usd_h=slot.usd_h, granted_s=run_s, train_s=train_s,
                    rows=s["rows"]["train"])
        bundle = sd / "bundle"
        r.record["bundle"] = stage_bundle(bundle, Path(s["set"]), Path(s["fixed"]), self.look["config"], self.ncfg)
        back = sd / "back"
        jid = re.sub(r"[^\w-]", "", f"{self.candidate}-{self.night}-{r.id}")[:60]
        t0 = time.time()
        try:
            res = runner.run(slot, bundle, jid, self.look, run_s, train_s, back)
        finally:
            r.wall_s = time.time() - t0
            with self.tsvc.lock:
                self.tsvc.budget.spent_s -= run_s + SETUP_S
                self.tsvc.budget.spent_usd -= (run_s + SETUP_S) * slot.usd_h / 3600.0
                r.usd = self.tsvc.budget.charge(r.wall_s, slot.usd_h)
        r.record["box_run"] = {k: v for k, v in res.items() if k not in ("log",)}
        (self.out_dir / f"refresh-{r.id}.log").write_text((res.get("log") or "")[-200_000:])
        if res.get("error") or res.get("rc") != 0 or not (back / "preds.json").is_file():
            r.status, r.why, r.t1 = "failed", res.get("error") or f"exit {res.get('rc')}", time.time()
            self._respond(r.id, "error", f"look model refresh {r.id}: the GPU machine stopped after "
                                         f"{r.wall_s / 60:.1f} min; the station keeps its current look model\n")
            self._event("look-refresh-finished", id=r.id, ok=False, why=r.why[:300], wall_s=round(r.wall_s, 1),
                        usd=round(r.usd, 4))
            self._write(r)
            return
        self._decide(r, s, back)

    def _decide(self, r: Refresh, s: dict, back: Path) -> None:
        from vlm.sm import finalize as F
        from vlm.sm import submit as S
        preds = json.loads((back / "preds.json").read_text())
        F.verify_adapter(back)   # adapter.sha256 against the bytes (FinalizeError: failed)
        min_p = float(self.look["config"]["settle"]["min_p"])
        t = {}
        for part, d in (("day", Path(s["set"]) / "holdback.jsonl"), ("fixed", Path(s["fixed"]) / "holdback.jsonl")):
            rows = {x["id"]: x for x in (json.loads(line) for line in d.read_text().splitlines() if line.strip())}
            ids = preds[part]["ids"]
            rr = [rows[i] for i in ids]
            t[part] = {"before": VN.tables(rr, preds[part]["before"], min_p),
                       "after": VN.tables(rr, preds[part]["after"], min_p)}
        dec = VN.decide(t["day"]["before"], t["day"]["after"], t["fixed"]["before"], t["fixed"]["after"])
        tar = back.parent / "adapter.tar"
        entries = [(f"adapter/{p.name}", p) for p in sorted((back / "adapter").iterdir()) if p.is_file()]
        art = S.deterministic_tar(entries, tar)
        r.record.update(tables=t, decision=dec, train=preds.get("train"), memory=preds.get("memory"),
                        timing=preds.get("timing"), versions=preds.get("versions"), adapter_tar_sha256=art["sha256"],
                        adapter_bytes=art["bytes"])
        # every refreshed adapter is stored (auditable); only one the rule keeps may be named by a library
        stored = VN.put_adapter(self.run, tar, {
            "ship": bool(dec["ship"]), "parent_sha256": self.look["adapter_sha256"], "root_sha256": self.root_sha256,
            "base_sha256": self.look["base_sha256"], "config_sha256": K.config_sha(self.look["config"]),
            "candidate": self.candidate, "night": self.night, "refresh": r.id, "decision": dec,
            "rows": s["rows"], "train": {k: (preds.get("train") or {}).get(k) for k in
                                         ("steps", "train_s", "examples_seen", "deadline_hit")}})
        r.record["stored"] = {k: stored[k] for k in ("sha256", "bytes", "path")}
        if dec["ship"]:
            staged = back.parent / "look.json"
            staged.write_text(VN.pointer_text(stored["sha256"]))
            os.chmod(staged, 0o644)
            self.isolation.put_back(staged, f"lib/{VN.POINTER}")
        r.status, r.t1 = "ok", time.time()
        r.why = dec["why"]
        self._respond(r.id, "ok", self._answer(r, s, t, dec))
        self._event("look-refresh-finished", id=r.id, ok=True, ship=dec["ship"], wins=dec["wins"],
                    losses=dec["losses"], regressions=dec["regressions"], wall_s=round(r.wall_s, 1),
                    usd=round(r.usd, 4), adapter=stored["sha256"], shipped_adapter=dec["ship"])
        self._write(r)

    def _answer(self, r: Refresh, s: dict, t: dict, dec: dict) -> str:
        """Jane's answer: floor words and numbers only."""
        rows = s["rows"]
        lines = [f"look model refresh {r.id}: finished in {r.wall_s / 60:.1f} min",
                 f"learned from {rows['day_train']} of today's answers and records, plus {rows['replay']} it had "
                 f"learned from before ({(r.record.get('train') or {}).get('steps', 0)} steps)",
                 "agreement (balanced over the answers), current -> refreshed:",
                 f"  {'question':<9} {'today, orders it did not learn from':<38} standing check set"]
        qs = sorted(set(t["day"]["before"]) | set(t["fixed"]["before"]))

        def cell(part, q):
            b, a = t[part]["before"].get(q), t[part]["after"].get(q)
            if not b or b.get("balanced_accuracy") is None:
                return "-"
            return f"{b['balanced_accuracy']:.2f} -> {(a or {}).get('balanced_accuracy') or 0:.2f} (n {b['n']})"
        for q in qs:
            lines.append(f"  {q:<9} {cell('day', q):<38} {cell('fixed', q)}")
        if dec["ship"]:
            lines += [f"kept the refreshed look model: {dec['why'].replace('fixed held-back set', 'standing check set')}.",
                      f"lib/{VN.POINTER} now names it; your next rehearsal and the library you ship run with it."]
        else:
            why = dec["why"].replace("fixed held-back set", "standing check set").replace("day slice", "today's orders")
            lines += [f"kept the current look model: {why}. Nothing changed."]
        return "\n".join(lines) + "\n"

    # -- the night's end
    def close(self) -> None:
        self.closed = True

    def wait_until(self, t: float) -> None:
        th = self.thread
        if th is not None and th.is_alive():
            th.join(max(0.0, t - time.time()))

    def summary(self) -> dict:
        out = []
        for r in self.refreshes:
            rec = json.loads((self.out_dir / f"refresh-{r.id}.json").read_text()) \
                if (self.out_dir / f"refresh-{r.id}.json").is_file() else {"id": r.id, "status": r.status}
            out.append({k: rec.get(k) for k in ("id", "status", "why", "box", "wall_s", "usd", "decision", "stored",
                                                "memory", "timing", "set")})
        return {"refreshes": out, "usd": round(sum(r.usd for r in self.refreshes), 4),
                "min": round(sum(r.wall_s for r in self.refreshes) / 60, 2)}


class BoxLook:
    """Runs the refresh on one of OUR GPU lane boxes, through night.gpu BoxRunner's slot (acquire: the box with the
    most free GPU memory, never a guest box). Steps bounded; the box job dir is removed at the end."""

    def __init__(self, box_runner):
        self.br = box_runner

    def acquire(self, min_gpu_gb: float):
        return self.br.acquire(min_gpu_gb)

    def run(self, slot, bundle: Path, jid: str, look: dict, run_s: int, train_s: int, back: Path) -> dict:
        from stage import box as B
        from stage import vlmspec as VS
        box = slot.box
        res = {"rc": None, "error": None, "steps": {}}
        d = f"{BOX_DIR}/{jid}"
        t = time.time()
        try:
            B.install_skill(box, VS.job_look(look))   # base + the current adapter, sha256-checked, unpacked
            res["steps"]["install_s"] = round(time.time() - t, 1)
            t = time.time()
            rc, _, err = B.bash(box, f"rm -rf ~/{d} && mkdir -p ~/{d}", 60)
            if rc != 0:
                raise RuntimeError(f"job dir: {err[-200:]}")
            rc = B.rsync(box, f"{bundle}/", f"{d}/", 900)
            if rc != 0:
                raise RuntimeError(f"upload: rsync rc {rc}")
            res["steps"]["upload_s"] = round(time.time() - t, 1)
            t = time.time()
            rc, out, err = B.bash(box, run_script(jid, VS.box_extracted(look["base_sha256"]),
                                                  VS.box_extracted(look["adapter_sha256"]), run_s, train_s), run_s + 120)
            m = re.search(r"RC=(\d+)", out)
            res["rc"] = int(m.group(1)) if m else rc
            res["steps"]["run_s"] = round(time.time() - t, 1)
            t = time.time()
            back.mkdir(parents=True, exist_ok=True)
            B.rsync(box, f"{d}/out/", str(back) + "/", 900, down=True)
            for f in ("job.log", "gpu.csv", "apps.txt"):
                B.rsync(box, f"{d}/{f}", str(back.parent / f), 120, down=True)
            res["steps"]["pull_s"] = round(time.time() - t, 1)
            lp = back.parent / "job.log"
            res["log"] = lp.read_text(errors="replace")[-200_000:] if lp.is_file() else ""
            res["gpu"] = gpu_stats(back.parent / "gpu.csv")
            if res["rc"] == 124:
                res["error"] = "stopped at its time limit"
        except Exception as e:  # noqa: BLE001 - reported, never raised into the night
            res["error"] = f"{type(e).__name__}: {e}"[:300]
        finally:
            try:
                B.bash(box, f"rm -rf ~/{d}", 120)
            except Exception:  # noqa: BLE001
                pass
        return res


def gpu_stats(p: Path) -> dict:
    """nvidia-smi samples (ts, used MiB, total MiB, util %) -> {"samples", "used_max_gb", "used_min_gb", "total_gb",
    "util_mean"} (the whole GPU: Isaac lanes and every other tenant included)."""
    rows = []
    for line in (p.read_text().splitlines() if p.is_file() else []):
        try:
            ts, used, total, util = [float(x) for x in line.split(",")[:4]]
        except ValueError:
            continue
        rows.append((ts, used, total, util))
    if not rows:
        return {"samples": 0}
    return {"samples": len(rows), "used_max_gb": round(max(r[1] for r in rows) / 1024, 2),
            "used_min_gb": round(min(r[1] for r in rows) / 1024, 2), "total_gb": round(rows[0][2] / 1024, 2),
            "util_mean": round(sum(r[3] for r in rows) / len(rows), 1)}
