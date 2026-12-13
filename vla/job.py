"""The hand skill's gen-level training job (D59, docs/concepts/vla-skill.md): one per VLA candidate, before its day.

    from vla import job as VJ
    rec = VJ.run_for_round(run, cand_id, cand_dir, exam)    # stage/round.py, before the day; None = not a VLA round
        -> rounds/<id>/vla.json  {"ok": true, "ckpt_sha256", "ckpt_local", "encoder_sha256", "encoder_local", "config",
                                  "config_sha256", "cached", "usd", "gpu_min", "box", "diversity", "metrics", ...}
        or rounds/<id>/vla-invalid.json (the candidate is screened out, never scored; pack.ts dropNoChange)

    python3 -m vla.job run --run RUN --cand-id ID --cand-dir DIR [--exam FILE] [--campaigns jh-vla] [--fake]

Steps: (1) cache: a checkpoint for the sha256 of the candidate's vla/config.json in the models store is reused (a
promoted config: no job, no spend); (2) the train-only selection (vla.data.select) and its manifest (vla.manifest,
LeakError = refused); (3) the label diversity (vla.data.diversity: Hill q=1 per axis) on this host; (4) the bundle on
one of OUR GPU boxes through the D53 sandbox (night.gpu: bubblewrap as jtrain, no network, the bundle sha256-verified
on the box): work/shiftlogs = the episodes (read-only), work/lib = the code, the frozen encoder and the pinned
diversity encoder (read-only), work/jobs/vla = the job script + the config (read-write; out/ comes back); in the job,
the Vendi pre-step (D60's DINOv2-small over the episodes' top frames) then vla/train.py with a deadline inside the
grant; (5) the checkpoint by sha256 into /data/jane-hegemon/models/<run>/vla/<config sha8>/ (read-only, index.jsonl)
with checkpoints.json (sha256, diversity, metrics); (6) metering: the box from acquisition to clean-up at its $/h
(the `vla-train` event, vla.json usd -> the round's overhead and scripts/spend.py `vla_train`).
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

from vla import key as VK

REPO = Path(__file__).resolve().parents[1]
MODELS_ROOT = Path(os.environ.get("JH_MODELS_ROOT", "/data/jane-hegemon/models"))
ENCODER_STORE = MODELS_ROOT / "vla-encoder"
STAGE_ROOT = Path(os.environ.get("JH_VLA_STAGE", "/data/jane-hegemon/vla/stage"))
JOB = "vla"
# box-side steps (s): bigger bundles than a night job's (the episodes), so longer uploads; the reserve covers them
STEP_S = {"ensure": 120, "lab": 60, "prep": 30, "upload": 900, "verify": 180, "launch": 30, "poll_over": 60,
          "inspect": 30, "pull": 120, "cleanup": 60}
RESERVE_S = sum(STEP_S.values()) + 15 * (len(STEP_S) + 1)
SAVE_MARGIN_S = 240      # the training script stops this long before the box's own timeout, to save
LIB_CODE = ("floor/__init__.py", "floor/vlanet.py", "floor/vlaio.py", "vla/__init__.py", "vla/key.py", "vla/train.py")
SHARDS_ROOT = Path(os.environ.get("JH_VLA_SHARDS", "/data/jane-hegemon/vla/shards"))
ARCHIVE = REPO / "vla" / "archive.json"


def archive_for(sha: str | None) -> Path | None:
    """The committed archive manifest (vla/archive.json, or a superset such as vla/archive-ms.json: the audited archive
    plus the multi-scene set's teacher episodes, D68) whose sha256 is the one the exam key pins; None without a pin.
    A pin that names no committed file falls back to vla/archive.json, which vla.manifest then refuses (sha mismatch)."""
    if not sha:
        return None
    import hashlib  # noqa: PLC0415
    for f in sorted((REPO / "vla").glob("archive*.json")):
        if hashlib.sha256(f.read_bytes()).hexdigest() == sha:
            return f
    return ARCHIVE


def log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} vla-job: {msg}", file=sys.stderr, flush=True)


def _jdump(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=str) + "\n")
    tmp.replace(p)


def sha256_file(p: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------------------------------------ budget
def grant(key: dict, usd_h: float | None) -> tuple[int | None, str]:
    """The job's run time on the box: its worst-case metered box time (run + RESERVE_S) within the candidate's dollars
    and GPU minutes. -> (run seconds, "") or (None, why). Fail closed: no price = no job."""
    if not usd_h or usd_h <= 0:
        return None, "the GPU box's price is unknown"
    t = key["train"]
    run_s = int(min(60.0 * float(t["max_gpu_min"]) - RESERVE_S,
                    float(t["max_usd_per_candidate"]) / usd_h * 3600.0 - RESERVE_S))
    if run_s < 300 + SAVE_MARGIN_S:
        return None, f"the candidate's training cap (${t['max_usd_per_candidate']}, {t['max_gpu_min']} GPU-min) is too small"
    return run_s, ""


# ------------------------------------------------------------------------------------------------ the store
def store_dir(run: Path, cfg_sha: str) -> Path:
    return MODELS_ROOT / Path(run).name / "vla" / cfg_sha[:16]


def cached(run: Path, cfg_sha: str) -> dict | None:
    """A checkpoint already trained for this config sha in this run (a promoted VLA's, or a resumed round's)."""
    p = store_dir(run, cfg_sha) / "checkpoints.json"
    try:
        rec = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    ck = store_dir(run, cfg_sha) / rec.get("sha256", "-")
    return rec if ck.is_file() and sha256_file(ck) == rec.get("sha256") else None


def put_checkpoint(run: Path, cfg_sha: str, src: Path, rec: dict) -> dict:
    d = store_dir(run, cfg_sha)
    d.mkdir(parents=True, exist_ok=True)
    sha = sha256_file(src)
    dst = d / sha
    if not dst.exists():
        tmp = d / f".{sha}.tmp-{os.getpid()}"
        shutil.copyfile(src, tmp)
        if sha256_file(tmp) != sha:
            tmp.unlink()
            raise OSError("checkpoint copy does not match its sha256")
        os.chmod(tmp, 0o444)
        tmp.replace(dst)
    out = {**rec, "sha256": sha, "bytes": dst.stat().st_size, "path": str(dst),
           "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    with open(d / "index.jsonl", "a") as f:
        f.write(json.dumps(out, default=str) + "\n")
    _jdump(d / "checkpoints.json", out)
    return out


def encoder_path(key: dict) -> Path:
    p = ENCODER_STORE / key["encoder"]["sha256"]
    if not p.is_file():
        raise FileNotFoundError(f"the frozen encoder {key['encoder']['sha256'][:12]} is not in {ENCODER_STORE}")
    return p


# ------------------------------------------------------------------------------------------------ the bundle
JOB_MAIN = r'''"""The hand skill's training job inside the sandbox: the Vendi pre-step (measurement only), then vla/train.py."""
import json, os, sys, time
sys.path[:0] = ["/work/lib", "/work/lib/jhdiv"]
cfg = json.load(open("job.json"))
os.makedirs("out", exist_ok=True)
t_end = time.time() + float(cfg["deadline_s"])
vis = {}
try:   # D60: the pinned encoder over the episodes' top frames (<= 512, spread over the episodes); never a gate
    import numpy as np, glob
    from floor import vlaio
    import embed
    root = "/tmp/frames"
    eps = sorted(glob.glob("/work/shiftlogs/episodes/*.npz"))
    per = max(1, 512 // max(1, len(eps)))
    for p in eps:
        ep = vlaio.read_episode(p)
        cam = "top" if "top" in ep["cams"] else ep["cams"][0]
        n = len(ep["obs_idx"])
        d = os.path.join(root, os.path.basename(p)[:-4]); os.makedirs(d, exist_ok=True)
        for j in sorted({min(n - 1, int((k + 0.5) * n / per)) for k in range(min(per, n))}):
            open(os.path.join(d, f"{j:05d}_top.jpg"), "wb").write(vlaio.jpeg_bytes(ep, cam, j))
    enc = embed.Encoder.load("/work/lib/jhdiv", pin=cfg.get("div_pin"))
    vis = embed.measure_frames(enc, embed.Path(root), 512)
    del enc
except Exception as e:  # noqa: BLE001
    vis = {"error": f"{type(e).__name__}: {e}"[:300]}
json.dump(vis, open("out/diversity_visual.json", "w"))
print("DIVERSITY " + json.dumps(vis), flush=True)
from vla import train as T
left = t_end - time.time()
sys.exit(T.main(["--episodes", "/work/shiftlogs", "--config", "config.json", "--encoder", "/work/lib/encoder.pt",
                 "--out", "out", "--deadline-s", str(int(max(60, left)))]))
'''


def build_bundle(dest: Path, selection: dict, cfg: dict, key: dict, exam: dict, deadline_s: int) -> tuple[dict, str]:
    """dest/work/{shiftlogs (the episodes: vla.manifest's bundle, checked file by file), lib (code, the frozen
    encoder, the pinned diversity encoder), jobs/vla (the job script + config)} -> (the data manifest, the sha256sums
    of every file under work/ for the box side). Fail closed: LeakError from vla.manifest."""
    from vla import manifest as VM
    w = dest / "work"
    data = w / "shiftlogs"
    shards = SHARDS_ROOT / f"archive-{key['archive']['manifest_sha256'][:8]}" if key.get("archive") else SHARDS_ROOT
    VM.stage_bundle(data, selection, shards, holdback=True)
    man = VM.build_manifest(data, selection, exam,
                            archive=archive_for((key.get("archive") or {}).get("manifest_sha256")))
    VM.verify(data, man)
    lib = w / "lib"
    for rel in LIB_CODE:
        (lib / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, lib / rel)
    shutil.copyfile(encoder_path(key), lib / "encoder.pt")
    div = lib / "jhdiv"
    div.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO / "night" / "embed.py", div / "embed.py")
    shutil.copyfile(REPO / "night" / "diversity.py", div / "diversity.py")
    from night import embed as EMB
    for f in ("weights.npz", "encoder.json"):
        if (EMB.ASSET_DIR / f).is_file():
            shutil.copyfile(EMB.ASSET_DIR / f, div / f)
    jd = w / "jobs" / JOB
    jd.mkdir(parents=True, exist_ok=True)
    (jd / "train.py").write_text(JOB_MAIN)
    (jd / "config.json").write_text(json.dumps({**cfg, "chunk": dict(key["chunk"])}, indent=1, sort_keys=True) + "\n")
    (jd / "job.json").write_text(json.dumps({"deadline_s": int(deadline_s), "div_pin": EMB.WEIGHTS_SHA256}) + "\n")
    sums = "".join(f"{e['sha256']}  shiftlogs/{e['path']}\n" for e in man["files"])
    sums += f"{sha256_file(data / 'manifest.json')}  shiftlogs/manifest.json\n"
    for p in sorted(x for x in (lib, w / "jobs") for x in x.rglob("*") if x.is_file()):
        sums += f"{sha256_file(p)}  {p.relative_to(w)}\n"
    for p in w.rglob("*"):
        if p.is_symlink() or not (p.is_file() or p.is_dir()):
            raise ValueError(f"{p}: a link or special file in the bundle")
    return man, sums


def manifest_sha(man: dict) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(man, sort_keys=True).encode()).hexdigest()


# ------------------------------------------------------------------------------------------------ the box
class Runner:
    """Our GPU boxes (night.gpu.BoxRunner's acquisition and sandbox) with the VLA job's longer box-side steps."""

    def __init__(self, campaigns: str | None = None, tz: str | None = None):
        from night import gpu as G
        self.G = G
        rt_lab = STAGE_ROOT / "rt-lab"
        rt_lab.mkdir(parents=True, exist_ok=True)   # the job imports no robot module: an empty lab dir
        self.br = G.BoxRunner(rt_lab, "vla", campaigns=campaigns or os.environ.get("JH_VLA_CAMPAIGNS"), tz=tz)

    def acquire(self, min_gpu_gb: float):
        return self.br.acquire(min_gpu_gb)

    def run(self, slot, bundle: Path, jid: str, sums: str, run_s: int, back: Path) -> dict:
        from stage import box as B
        G = self.G
        box = slot.box
        jd = f"{G.BOX_ROOT}/jobs/{jid}"
        rt = f"{G.BOX_ROOT}/rt/{self.br.key}"
        pidf = f"~/.jane-hegemon/jobs/train-{jid}.pid"
        res = {"rc": None, "timed_out": False, "log": "", "out_bytes": 0, "pulled": False, "error": None}
        launched = False
        try:
            self.br._ensure(box)
            if B.bash(box, f"rm -rf {jd}; mkdir -p {jd}", STEP_S["prep"])[0] != 0:
                raise RuntimeError("job dir")
            if B.rsync(box, f"{bundle}/work/", f"{jd}/work/".replace(G.BOX_HOME + "/", ""), STEP_S["upload"]) != 0:
                raise RuntimeError("upload failed")
            if "\nSUMS_EOF" in "\n" + sums:
                raise RuntimeError("manifest sums")
            rc, out, err = B.bash(box, f"set -e; cd {jd}/work; cat > ../sums <<'SUMS_EOF'\n{sums}SUMS_EOF\n"
                                       f"sha256sum -c --quiet --strict ../sums; echo SUMS_OK", STEP_S["verify"])
            if rc != 0 or "SUMS_OK" not in out:
                raise RuntimeError(f"the bundle on the box does not match its manifest: {(out + err)[-300:]}")
            argv = G.sandbox_argv(rt, jd, JOB, run_s, slot.devices, {**G.job_env(self.br.tz), "OMP_NUM_THREADS": "8"})
            G.check_sandbox_argv(argv, jd, rt)
            inner = f"{shlex.join(argv)} > {jd}/log.txt 2>&1; echo $? > {jd}/rc; rm -f {pidf}"
            launch = (f"set -e; cd {jd}; sudo -n chown -R jtrain:jtrain work/jobs/{JOB}; "
                      f"chmod -R a+rX work/shiftlogs work/lib; mkdir -p ~/.jane-hegemon/jobs; "
                      f"nohup setsid bash -c {shlex.quote(inner)} > /dev/null 2>&1 < /dev/null & echo $! > {pidf}; "
                      f"echo LAUNCHED")
            rc, out, err = B.bash(box, launch, STEP_S["launch"])
            if rc != 0 or "LAUNCHED" not in out:
                raise RuntimeError(f"launch failed: {err[-300:]}")
            launched = True
            t_end = time.time() + run_s + 30
            while time.time() < t_end:
                time.sleep(min(15.0, max(0.0, t_end - time.time())))
                rc, out, _ = B.ssh(box, f"cat {jd}/rc 2>/dev/null || echo RUNNING", 20)
                s = out.strip().splitlines()[-1] if out.strip() else "RUNNING"
                if rc == 0 and s != "RUNNING":
                    res["rc"] = int(s) if s.lstrip("-").isdigit() else None
                    break
            else:
                res["timed_out"] = True
            if res["rc"] == 124:
                res["timed_out"] = True
            rc, out, _ = B.bash(box, f"du -sb {jd}/work/jobs/{JOB}/out 2>/dev/null | cut -f1 || true; echo ---; "
                                     f"tail -c {G.LOG_MAX} {jd}/log.txt 2>/dev/null || true", STEP_S["inspect"])
            head, _, tail = out.partition("---\n")
            nb = int(head.strip()) if head.strip().isdigit() else 0
            res["out_bytes"], res["log"] = nb, tail
            if 0 < nb <= G.OUT_MAX_MB * 1e6:
                back.mkdir(parents=True, exist_ok=True)
                src = f"{jd}/work/jobs/{JOB}/out/".replace(G.BOX_HOME + "/", "")
                res["pulled"] = B.rsync(box, src, f"{back}/", STEP_S["pull"], down=True,
                                        extra=["--no-links", "--chmod=Du+rwx,Fu+rw"]) == 0
            elif nb > G.OUT_MAX_MB * 1e6:
                res["error"] = f"output over {G.OUT_MAX_MB} MB, not copied back"
        except Exception as e:  # noqa: BLE001 - the job failed: the candidate is invalid, the round says why
            res["error"] = f"{type(e).__name__}: {e}"[:300]
        finally:
            stop = (f"P=$(cat {pidf} 2>/dev/null); if [ -n \"$P\" ] && [ \"$(ps -o pgid= -p $P | tr -d ' ')\" = \"$P\" ]; "
                    f"then sudo -n kill -TERM -- -$P; sleep 5; sudo -n kill -KILL -- -$P 2>/dev/null; fi; " if launched else "")
            try:
                B.bash(box, f"{stop}sudo -n rm -rf --one-file-system {jd}; rm -f {pidf}", STEP_S["cleanup"])
            except Exception as e:  # noqa: BLE001
                log(f"clean-up of {jid} on {box.name}: {e!r}")
        return res


# ------------------------------------------------------------------------------------------------ the round's phase
def candidate_config(cand_dir: Path | None) -> str | None:
    p = Path(cand_dir) / VK.CONFIG_FILE if cand_dir else None
    return p.read_text() if p and p.is_file() else None


def invalid(rd: Path, why: str, **kw) -> dict:
    rec = {"ok": False, "invalid": True, "why": why, **kw, "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    _jdump(rd / "vla-invalid.json", rec)
    return rec


def run_for_round(run: Path, cand_id: str, cand_dir: Path | None, exam: dict, fake: bool = False,
                  runner: Runner | None = None, event=None) -> dict | None:
    """The phase before a candidate's day. None: no key or no vla/config.json (the round is exactly as before).
    Otherwise vla.json (ok) or vla-invalid.json (screened out). Resumable: a finished vla.json is returned as is."""
    key = VK.exam_key(exam)
    text = candidate_config(cand_dir)
    if key is None or text is None:
        return None
    run, rd = Path(run), Path(run) / "rounds" / cand_id
    rd.mkdir(parents=True, exist_ok=True)   # (a round made it already; a standalone run has none yet)
    for name in ("vla.json", "vla-invalid.json"):
        p = rd / name
        if p.exists():
            return json.loads(p.read_text())
    ev = event or (lambda e: None)
    try:
        cfg = VK.check_config(json.loads(text), key)
    except ValueError as e:
        return invalid(rd, f"config: {e}")
    cfg_sha = VK.config_sha(text)
    base = {"config": cfg, "config_sha256": cfg_sha, "encoder_sha256": key["encoder"]["sha256"]}
    if fake:   # JH_FAKE rounds: no box, no model; the skill never runs in fake rows
        rec = {"ok": True, "fake": True, **base, "usd": 0.0, "gpu_min": 0.0}
        _jdump(rd / "vla.json", rec)
        return rec
    hit = cached(run, cfg_sha)
    if hit:
        rec = {"ok": True, "cached": True, **base, "ckpt_sha256": hit["sha256"], "ckpt_local": hit["path"],
               "encoder_local": str(encoder_path(key)), "usd": 0.0, "gpu_min": 0.0, "metrics": hit.get("metrics"),
               "diversity": hit.get("diversity")}
        _jdump(rd / "vla.json", rec)
        ev({"event": "vla-train", "candidate": cand_id, "cached": True, "ckpt": hit["sha256"][:12], "usd": 0.0})
        return rec
    t0 = time.time()
    try:
        return _train(run, rd, cand_id, cfg, cfg_sha, key, exam, base, runner or Runner(), ev)
    except Exception as e:  # noqa: BLE001 - any failure = invalid, with the reason
        log(f"{cand_id}: {e!r}\n{traceback.format_exc()[-1500:]}")
        rec = invalid(rd, f"{type(e).__name__}: {e}"[:400], **base, wall_s=round(time.time() - t0, 1))
        ev({"event": "vla-train", "candidate": cand_id, "ok": False, "why": rec["why"][:300], "usd": rec.get("usd", 0.0)})
        return rec


def _select(run: Path, cfg: dict, key: dict, exam: dict) -> dict:
    """The candidate's data block over the archive shards the exam pins and the run's recorded train cells."""
    from vla import data as VD
    idx = None
    if key.get("archive"):
        p = SHARDS_ROOT / f"archive-{key['archive']['manifest_sha256'][:8]}" / "index.json"
        idx = json.loads(p.read_text()) if p.is_file() else None
        if idx is None:
            log(f"no archive shards at {p}: the archive sources are empty")
    problems: list = []
    lineage = VD.scan_run(run, exam, problems=problems)
    sel = VD.select(cfg, key, idx, lineage, seed=0, exam=exam)
    sel["scan_problems"] = len(problems)
    return sel


def _train(run, rd, cand_id, cfg, cfg_sha, key, exam, base, runner: Runner, ev) -> dict:
    from vla import data as VD
    sel = _select(run, cfg, key, exam)
    if not sel.get("train"):
        return invalid(rd, "no training data selected", **base)
    labels = VD.diversity(sel)   # D60 axes on this host (labels only; the pictures' Vendi runs in the job)
    ev({"event": "vla-train-diversity", "candidate": cand_id, "diversity": data_diversity(labels, None)})
    slot = runner.acquire(float(key["train"]["min_gpu_gb"]))
    if slot is None:
        return invalid(rd, "no GPU box with room for the job", **base, diversity={"labels": labels})
    run_s, why = grant(key, slot.usd_h)
    if run_s is None:
        return invalid(rd, why, **base)
    STAGE_ROOT.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f"{cand_id}-", dir=STAGE_ROOT))
    t_acq = time.time()
    ev({"event": "vla-train-started", "candidate": cand_id, "box": slot.name, "usd_h": slot.usd_h, "run_min": round(run_s / 60, 1),
        "episodes": len(sel["train"])})
    try:
        man, sums = build_bundle(stage, sel, cfg, key, exam, run_s - SAVE_MARGIN_S)
        jid = f"vla-{cand_id}-{int(time.time())}"[:60]
        res = runner.run(slot, stage, jid, sums, run_s, stage / "back")
    finally:
        wall = time.time() - t_acq
    usd = round(wall * slot.usd_h / 3600.0, 4)
    meter = {"usd": usd, "gpu_min": round(wall / 60.0, 2), "box": slot.name, "usd_h": slot.usd_h, "run_s": run_s,
             "rc": res.get("rc"), "timed_out": res.get("timed_out")}
    (rd / "vla-train.log").write_text(res.get("log") or "")
    ck = stage / "back" / "ckpt.pt"
    if res.get("error") or res.get("timed_out") or res.get("rc") != 0 or not ck.is_file():
        shutil.rmtree(stage, ignore_errors=True)
        why = res.get("error") or ("over its cap" if res.get("timed_out") else f"the job ended rc {res.get('rc')} without a model")
        ev({"event": "vla-train", "candidate": cand_id, "ok": False, "why": why, **meter})
        return invalid(rd, why, **base, **meter, diversity={"labels": labels})
    rd_back = lambda n: json.loads((stage / "back" / n).read_text()) if (stage / "back" / n).is_file() else None  # noqa: E731
    metrics, visual = rd_back("metrics.json"), rd_back("diversity_visual.json")
    div = {"labels": labels, "visual": visual}
    pub = data_diversity(labels, visual)
    _jdump(rd / "vla-diversity.json", {"data_diversity": pub, "labels": labels, "visual": visual})
    stored = put_checkpoint(run, cfg_sha, ck, {"candidate": cand_id, "config_sha256": cfg_sha, "metrics": metrics,
                                               "data_diversity": pub, "diversity": div,
                                               "manifest": {"episodes": len(sel["train"]),
                                                                              "sha256": manifest_sha(man),
                                                                              "counts": man.get("counts")}, **meter})
    shutil.rmtree(stage, ignore_errors=True)
    rec = {"ok": True, "cached": False, **base, "ckpt_sha256": stored["sha256"], "ckpt_local": stored["path"],
           "encoder_local": str(encoder_path(key)), **meter, "metrics": metrics, "diversity": div,
           "selection": {"counts": sel.get("counts"), "rules": sel.get("rules"), "scan_problems": sel.get("scan_problems")},
           "manifest": {"sha256": manifest_sha(man), "counts": man.get("counts"), "bytes": man.get("bytes")}}
    rec["data_diversity"] = pub
    _jdump(rd / "vla.json", rec)
    ev({"event": "vla-train", "candidate": cand_id, "ok": True, "ckpt": stored["sha256"][:12], **meter, "diversity": pub})
    return rec


def data_diversity(labels: dict | None, visual: dict | None) -> dict | None:
    """D60's public form (night.divjob.public: {by, n, effective, distinct, vendi}) of the job's numbers: the effective
    number per axis over the training episodes (vla.data.diversity) and the pinned encoder's Vendi from the job."""
    from night import divjob
    ep = (labels or {}).get("episodes") or {}
    return divjob.public({"by": "episodes", "n": ep.get("n"), "axes": ep.get("axes") or {}, "visual": visual or {}})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="vla.job")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--run", required=True)
    r.add_argument("--cand-id", required=True)
    r.add_argument("--cand-dir", required=True)
    r.add_argument("--exam", default=os.environ.get("JH_EXAM"))
    r.add_argument("--campaigns", default=None)
    r.add_argument("--fake", action="store_true")
    a = ap.parse_args(argv)
    exam = json.loads(Path(a.exam).read_text())
    run = Path(a.run)

    def ev(e):
        with open(run / "events.jsonl", "a") as f:
            f.write(json.dumps({**e, "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}) + "\n")
    rec = run_for_round(run, a.cand_id, Path(a.cand_dir), exam, fake=a.fake,
                        runner=None if a.fake else Runner(campaigns=a.campaigns), event=ev)
    print(json.dumps(rec, indent=1, default=str))
    return 0 if rec and rec.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
