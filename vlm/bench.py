"""The look skill's latency bench (D61): p50/p95 of `floor.vlmnet.Look.ask_many` on this GPU, warm, synchronised.

    python3 -m vlm.bench --base qwen3.5-2b=DIR --base qwen3.5-0.8b=DIR [--adapter qwen3.5-0.8b=DIR] --frames DIR
                         [--calls 200] [--out bench.json]

Grid: model x cams (1 = top, 3 = top + wrists) x px (256 = the logged size; 512) x questions batched (1, 2). Frames
are the dataset's logged JPEGs upscaled to a 640 x 480 raw array (a live camera frame), so every call pays the
logger's preprocessing (`prep`) like a lane would. Also the split of one call (prep, processor, prefill) and the peak
GPU memory per model. Runs on the GPU box only (torch); prints JSON.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from floor import vlmnet as N   # noqa: E402

CTX = {"task": "Pick up the white ball from the dish, then place the ball in the alumina boat",
       "stage": "inspect densetone: wrist camera"}


def pct(xs, q):
    s = sorted(xs)
    return round(s[min(len(s) - 1, max(0, int(round(q * len(s))) - 1))], 2)


def raw_frames(frames_dir: Path, n: int = 8) -> list[dict]:
    import numpy as np
    from PIL import Image
    jpgs = sorted(frames_dir.glob("*.jpg"))[:3 * n]
    sets = []
    for i in range(0, len(jpgs) - 2, 3):
        sets.append({c: np.asarray(Image.open(jpgs[i + k]).convert("RGB").resize((640, 480)))
                     for k, c in enumerate(("top", "wrist_l", "wrist_r"))})
    return sets


def split(look, frames, qs, cams) -> dict:
    """One call's parts (ms): prep, processor, prefill (synchronised)."""
    import torch
    t0 = time.perf_counter()
    cs, ims = look._frames(frames, cams)
    t1 = time.perf_counter()
    batch = N.encode(look.proc, [(q, c, cs, ims) for q, c in qs], look.px).to(look.device)
    torch.cuda.synchronize()
    t2 = time.perf_counter()
    with torch.inference_mode():
        N.letter_logits(look.model, batch, look.ids)
    torch.cuda.synchronize()
    t3 = time.perf_counter()
    return {"prep_ms": round((t1 - t0) * 1e3, 2), "processor_ms": round((t2 - t1) * 1e3, 2),
            "prefill_ms": round((t3 - t2) * 1e3, 2), "tokens": int(batch["input_ids"].shape[1])}


def bench(name: str, base: str, adapter: str | None, sets: list[dict], calls: int, warm: int = 10) -> dict:
    import torch
    out = {"model": name, "adapter": bool(adapter), "rows": []}
    for px in (256, 512):
        N._CACHE.clear()
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
        look = N.load(base, adapter, "cuda", px=px)
        q1 = sorted(look.questions)[0] if look.questions else "monitor"
        for ncam, cams in ((1, ["top"]), (3, ["top", "wrist_l", "wrist_r"])):
            for nq, qs in ((1, [(q1, CTX)]), (2, [(q1, CTX), ("hand", CTX)])):
                ms = []
                for k in range(warm + calls):
                    r = look.ask_many(qs, sets[k % len(sets)], cams)
                    if k >= warm:
                        ms.append(r[0]["ms"])
                row = {"cams": ncam, "px": px, "questions": nq, "n": len(ms), "p50_ms": pct(ms, 0.5),
                       "p95_ms": pct(ms, 0.95), "mean_ms": round(sum(ms) / len(ms), 2),
                       "split": split(look, sets[0], qs, cams)}
                out["rows"].append(row)
                print(json.dumps({"model": name, **row}), flush=True)
        out[f"peak_mem_gb_px{px}"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
        del look
        N._CACHE.clear()
    out["versions"] = N.env_info()
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m vlm.bench")
    ap.add_argument("--base", action="append", required=True, help="name=snapshot dir")
    ap.add_argument("--adapter", action="append", default=[], help="name=adapter dir")
    ap.add_argument("--frames", required=True, help="a dir of logged JPEGs (dataset images/)")
    ap.add_argument("--calls", type=int, default=200)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    sets = raw_frames(Path(a.frames))
    ads = dict(x.split("=", 1) for x in a.adapter)
    res = [bench(n, d, ads.get(n), sets, a.calls) for n, d in (x.split("=", 1) for x in a.base)]
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
