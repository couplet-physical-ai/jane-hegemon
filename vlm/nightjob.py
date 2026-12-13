"""The look skill's night refresh, box side (D67; docs/concepts/vlm-skill.md "Night distillation (v2)"): ONE process on
a lane GPU continues the current adapter on the night's set and scores both adapters on the same rows.

    python -m vlm.nightjob --base BASE_DIR --adapter ADAPTER_DIR --set SET --fixed FIXED --out OUT --config CFG.json
                           --night NIGHT.json --train-s SECONDS [--seed 61]

1. the base + the current adapter (trainable LoRA continuation: vlm/train/entry.py build with the adapter);
2. the current adapter's choice probabilities on the day slice (SET/holdback.jsonl) and the fixed held-back set
   (FIXED/holdback.jsonl), eval mode;
3. vlm/train/entry.py train_loop on SET/train.jsonl (epochs, lr, batch from the candidate's `night` block; rows carry
   their final weight, so every source weight is 1 here), stopped at --train-s;
4. the refreshed adapter's probabilities on the same rows;
5. OUT/adapter/ (peft files + look.json: the current one's, plus `night_parent`), OUT/adapter.sha256, OUT/preds.json
   {"day": {"ids", "before", "after"}, "fixed": {...}, "train": train_loop's record, "memory": {...}, "timing": {...}}.

The ship decision is the driver's (vlm/night.py decide, over these probabilities and its own copy of the rows).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def gpu_mem() -> dict:
    import torch
    if not torch.cuda.is_available():
        return {}
    free, total = torch.cuda.mem_get_info()
    return {"free_gb": round(free / 2**30, 2), "total_gb": round(total / 2**30, 2)}


def main(argv=None) -> int:
    from vlm.train import entry as E   # the hider + vendor path first
    from vlm import key as K
    ap = argparse.ArgumentParser(prog="vlm/nightjob.py")
    for a in ("--base", "--adapter", "--set", "--fixed", "--out", "--config", "--night"):
        ap.add_argument(a, required=True)
    ap.add_argument("--train-s", type=int, required=True)
    ap.add_argument("--seed", type=int, default=E.SEED)
    a = ap.parse_args(argv)
    import random

    import torch
    from floor import vlmnet as N
    t0 = time.time()
    out, sd, fd = Path(a.out), Path(a.set), Path(a.fixed)
    out.mkdir(parents=True, exist_ok=True)
    night = json.loads(Path(a.night).read_text())
    cfg = K.check_config(json.loads(Path(a.config).read_text()), {})
    cfg["model"].update(epochs=int(night["epochs"]), lr=float(night["lr"]), batch=int(night["batch"]))
    cfg["data"]["sources"] = {s: 1.0 for s in K.SOURCES}     # the rows carry their final weight
    random.seed(a.seed)
    torch.manual_seed(a.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    px = int(cfg["model"]["image_px"])
    train = E.load_rows(sd / "train.jsonl", cfg)
    day = E.load_rows(sd / "holdback.jsonl", cfg)
    fixed = E.load_rows(fd / "holdback.jsonl", cfg)
    E.log(f"night refresh: {len(train)} training rows, day slice {len(day)}, fixed {len(fixed)}, device {device}")
    if not train:
        raise SystemExit("no training rows")
    mem0 = gpu_mem()
    fs, ff = E.Frames(sd, px), E.Frames(fd, px)
    t_load = time.time()
    model, proc, counts = E.build(N.snapshot_dir(a.base), cfg, device, Path(a.adapter), train=True)
    load_s = time.time() - t_load
    if device.startswith("cuda"):
        torch.cuda.reset_peak_memory_stats()
    train_micro, score_micro = E.MICRO, int(os.environ.get("JH_LOOK_SCORE_MICRO", "16"))

    def scores():   # inference only: bigger batches (the forward is launch-bound), then back to the training micro-batch
        E.MICRO = score_micro
        try:
            return {"day": E.score(model, proc, day, fs, device, px, tuned=True),
                    "fixed": E.score(model, proc, fixed, ff, device, px, tuned=True)}
        finally:
            E.MICRO = train_micro
    model.eval()
    t_b = time.time()
    before = scores()
    score0_s = time.time() - t_b
    rec = E.train_loop(model, proc, train, fs, cfg, device, time.time() + max(0, a.train_s), a.seed, px)
    peak_train = round(torch.cuda.max_memory_allocated() / 2**30, 2) if device.startswith("cuda") else None
    reserved = round(torch.cuda.max_memory_reserved() / 2**30, 2) if device.startswith("cuda") else None
    mem_train = gpu_mem()
    t_a = time.time()
    after = scores()
    score1_s = time.time() - t_a
    ad = out / "adapter"
    model.save_pretrained(str(ad))
    (ad / "README.md").unlink(missing_ok=True)
    mp = Path(a.adapter) / N.META_FILE
    meta = json.loads(mp.read_text()) if mp.is_file() else {"format": N.ADAPTER_FORMAT,
                                                            "questions": sorted({r["q"] for r in train}),
                                                            "cams": cfg["model"]["cams"], "px": px}
    meta["night_parent"] = N.adapter_sha256(a.adapter)
    (ad / N.META_FILE).write_text(json.dumps(meta, indent=1, sort_keys=True) + "\n")
    sums = E.write_adapter_sums(out)
    preds = {"format": "jh-vlm-night/1",
             "day": {"ids": [r["id"] for r in day], "before": before["day"], "after": after["day"]},
             "fixed": {"ids": [r["id"] for r in fixed], "before": before["fixed"], "after": after["fixed"]},
             "train": rec, "params": counts, "adapter_files": sums,
             "memory": {"before_load": mem0, "during_train": mem_train, "peak_allocated_gb": peak_train,
                        "peak_reserved_gb": reserved},
             "timing": {"load_s": round(load_s, 1), "score_before_s": round(score0_s, 1), "train_s": rec["train_s"],
                        "score_after_s": round(score1_s, 1), "wall_s": round(time.time() - t0, 1)},
             "versions": N.env_info(), "micro_batch": train_micro, "score_micro_batch": score_micro}
    (out / "preds.json").write_text(json.dumps(preds) + "\n")
    E.log(f"night refresh done: {rec['steps']} steps in {rec['train_s']} s, peak {peak_train} GB, "
          f"wall {preds['timing']['wall_s']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
