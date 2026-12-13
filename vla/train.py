"""The hand skill's gen-level training job (D59, docs/concepts/vla-skill.md): one VLA candidate's config -> a checkpoint.

Runs inside the D53 sandbox on the GPU box (night/gpu.py sandbox_argv: cwd /work/jobs/<name>, the bundle read-only,
outputs in ./out/, no network, torch/numpy/PIL only), or directly on a box for a smoke run:

    python3 train.py --episodes DIR --config vla_config.json --encoder encoder.pt --out out --deadline-s N [--smoke]

- DIR: jh-vla-episode/1 files (floor/vlaio.py, any depth). Only `split: train` episodes are used; `holdback` ones are
  never trained on (they give the val loss); anything else is skipped and counted.
- the config: the candidate's normalised vla/config.json (vla/key.py check_config), optionally with a "chunk"
  block {horizon, execute, action_hz} from the exam key (default 16 / 5 / 15).
- samples: an observation row -> the next `horizon` action rows, learned relative to the row's state (`--action-mode
  delta`, the default; the checkpoint returns absolute targets) (target_mask weights each row; past the episode's end
  the last row repeats), images of the config's cameras, the 14 state values, the episode's instruction. Per-source
  sampling weights from data.sources (a source's weight spread evenly over its samples). Random shift (4 px) +
  brightness/contrast jitter, AdamW + warm-up + cosine, EMA, bf16 autocast on CUDA.
- steps from the config, but the job stops in time to evaluate and save before --deadline-s (wall seconds since the
  job started); `stopped` in metrics.json says which.
- outputs: out/ckpt.pt (floor/vlanet.py checkpoint, the EMA weights) and out/metrics.json (losses, steps, wall,
  params, data counts, val loss on holdback episodes when there are any).
- --smoke: CPU, 2 steps, batch 2, no loader workers (unit tests; CI skips without torch).

The network and the recipe follow microVLA (https://github.com/KhushiJ2911/microVLA, MIT).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
from pathlib import Path

T_START = time.time()

try:  # in the repo
    from floor import vlaio, vlanet  # noqa: E402
except ImportError:  # in a job bundle: vlanet.py and vlaio.py next to train.py
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import vlaio  # type: ignore  # noqa: E402
    import vlanet  # type: ignore  # noqa: E402

MODEL_DEFAULTS = {"cams": ["top", "wrist_l", "wrist_r"], "width": 256, "layers": 6, "expert_width": 128,
                  "flow_steps": 10, "steps": 8000, "batch": 64, "lr": 0.0003, "ema": 0.999, "vision": "tune"}
SOURCE_DEFAULTS = {"teacher": 1.0, "shifts": 1.0, "recovered": 2.0, "archive": 0.5, "corrections": 0.5}
CHUNK_DEFAULTS = {"horizon": 16, "execute": 5, "action_hz": 15}


def load_config(path) -> dict:
    cfg = json.loads(Path(path).read_text())
    model = {**MODEL_DEFAULTS, **(cfg.get("model") or {})}
    data = dict(cfg.get("data") or {})
    data["sources"] = dict(data.get("sources") or SOURCE_DEFAULTS)
    chunk = {**CHUNK_DEFAULTS, **(cfg.get("chunk") or {})}
    return {**cfg, "model": model, "data": data, "chunk": chunk}


# ------------------------------------------------------------------------------------------------ augmentation
def augment(images, pad: int = 4):
    """Random shift (replicate padding) per image: uint8 [B, C, 3, H, W] -> same shape (microVLA)."""
    import torch  # noqa: PLC0415
    import torch.nn.functional as F  # noqa: PLC0415
    b, cams, ch, h, w = images.shape
    x = F.pad(images.flatten(0, 1).float(), (pad,) * 4, mode="replicate")
    shifts = torch.randint(2 * pad + 1, (b * cams, 2), device=images.device)
    y = shifts[:, 0, None, None] + torch.arange(h, device=x.device)[None, :, None]
    z = shifts[:, 1, None, None] + torch.arange(w, device=x.device)[None, None, :]
    out = x.permute(0, 2, 3, 1)[torch.arange(len(x), device=x.device)[:, None, None], y, z].permute(0, 3, 1, 2)
    return out.to(torch.uint8).reshape(images.shape)


def color_jitter(images, strength: float = 0.1):
    """Brightness/contrast jitter shared by a sample's cameras: uint8 [B, C, 3, H, W] (pixel range only)."""
    import torch  # noqa: PLC0415
    x = images.float()
    shape = (len(x), 1, 1, 1, 1)
    brightness, contrast = [torch.empty(shape, device=x.device).uniform_(1 - strength, 1 + strength) for _ in range(2)]
    mean = x.mean(dim=(-3, -2, -1), keepdim=True)
    return ((x - mean) * contrast + mean).mul_(brightness).round_().clamp_(0, 255).to(images.dtype)


# ------------------------------------------------------------------------------------------------ data
class Episodes:
    """Every usable episode in memory (JPEG bytes stay compressed) and the sample index."""

    def __init__(self, paths: list, cams: list, horizon: int, sources: dict, log=print, task_weights=None,
                 action_mode: str = "delta"):
        import numpy as np  # noqa: PLC0415
        self.cams, self.horizon = list(cams), int(horizon)
        self.eps, self.val_eps, self.skipped = [], [], {}
        self.texts: list[str] = []
        for p in paths:
            try:
                ep = vlaio.read_episode(p)
            except (OSError, ValueError, KeyError) as e:
                self._skip(f"unreadable ({type(e).__name__})")
                continue
            m = ep["meta"]
            if m.get("split") != "train":
                self._skip("not a train episode")
                continue
            missing = [c for c in self.cams if c not in ep["cams"]]
            if missing:
                self._skip(f"no camera {missing[0]}")
                continue
            if not len(ep["obs_idx"]):
                self._skip("no observations")
                continue
            instr = str(m.get("instruction") or "")
            if instr not in self.texts:
                self.texts.append(instr)
            ep["text"] = self.texts.index(instr)
            ep["path"] = str(p)
            if m.get("holdback"):
                self.val_eps.append(ep)
                continue
            src = str(m.get("source") or "")
            if src not in SOURCE_DEFAULTS:
                self._skip(f"unknown source {src!r}")
                continue
            ep["src"] = src
            if float(sources.get(src, 0) or 0) <= 0:
                self._skip(f"source {src} has weight 0")
                continue
            self.eps.append(ep)
        if not self.eps:
            raise SystemExit(f"no train episodes (skipped: {self.skipped})")
        # samples: (episode, observation) with a usable first target row
        ei, oi, wt, by_src = [], [], [], {}
        for k, ep in enumerate(self.eps):
            mask = ep["target_mask"]
            ok = [i for i, r in enumerate(ep["obs_idx"]) if mask[int(r)]]
            ei += [k] * len(ok)
            oi += ok
            by_src.setdefault(ep["src"], [0, 0])
            by_src[ep["src"]][0] += 1
            by_src[ep["src"]][1] += len(ok)
        self.sample_ep, self.sample_obs = np.asarray(ei, dtype=np.int64), np.asarray(oi, dtype=np.int64)
        tot_w = sum(float(sources.get(s, 0)) for s in by_src)
        tw = dict(task_weights or {})
        p = np.asarray([float(sources[self.eps[k]["src"]]) / tot_w / by_src[self.eps[k]["src"]][1]
                        * float(tw.get(self.eps[k]["meta"].get("task"), 1.0)) for k in ei])
        self.p = p / p.sum()
        self.by_source = {s: {"episodes": v[0], "samples": v[1], "weight": float(sources.get(s, 0))}
                          for s, v in sorted(by_src.items())}
        rows_s = np.concatenate([ep["state"] for ep in self.eps])
        if action_mode == "delta":   # every target row of (up to 50k) samples minus the sample's state
            rng = np.random.default_rng(0)
            pick = rng.choice(len(ei), size=min(len(ei), 50000), replace=False)
            rows_a = []
            for k in pick:
                ep = self.eps[ei[k]]
                r = int(ep["obs_idx"][oi[k]])
                rows = np.minimum(np.arange(r, r + self.horizon), ep["action"].shape[0] - 1)
                m = ep["target_mask"][rows].astype(bool)
                rows_a.append(ep["action"][rows][m] - ep["state"][r][None, :])
            rows_a = np.concatenate(rows_a)
        else:
            rows_a = np.concatenate([ep["action"][ep["target_mask"].astype(bool)] for ep in self.eps])
        self.norm = {"state": vlanet.fit_norm(rows_s), "action": vlanet.fit_norm(rows_a)}
        log(json.dumps({"data": {"episodes": len(self.eps), "holdback": len(self.val_eps), "samples": len(ei),
                                 "by_source": self.by_source, "skipped": self.skipped, "instructions": len(self.texts)}}))

    def _skip(self, why: str):
        self.skipped[why] = self.skipped.get(why, 0) + 1

    def item(self, ep: dict, i: int):
        """-> images uint8 [C, 3, px, px], state [14], text index, actions [H, 14], row mask [H]."""
        import numpy as np  # noqa: PLC0415
        r = int(ep["obs_idx"][i])
        T = ep["action"].shape[0]
        rows = np.minimum(np.arange(r, r + self.horizon), T - 1)
        ims = np.stack([vlaio.decode(ep, c, i) for c in self.cams]).transpose(0, 3, 1, 2)
        return ims, ep["state"][r], ep["text"], ep["action"][rows], ep["target_mask"][rows].astype(np.float32)

    def batch(self, rng, size: int, val: bool = False):
        import numpy as np  # noqa: PLC0415
        if val:
            picks = []
            for _ in range(size):
                ep = self.val_eps[rng.integers(len(self.val_eps))]
                picks.append((ep, int(rng.integers(len(ep["obs_idx"])))))
        else:
            ks = rng.choice(len(self.p), size=size, p=self.p)
            picks = [(self.eps[self.sample_ep[k]], int(self.sample_obs[k])) for k in ks]
        items = [self.item(ep, i) for ep, i in picks]
        return tuple(np.stack([it[j] for it in items]) for j in range(5))


class _Stream:
    """An endless batch stream for torch's DataLoader (each worker its own rng)."""

    def __init__(self, data: Episodes, batch: int, seed: int):
        self.data, self.batch, self.seed = data, batch, seed

    def make(self):
        import torch  # noqa: PLC0415
        data, batch, seed = self.data, self.batch, self.seed

        class It(torch.utils.data.IterableDataset):
            def __iter__(self):
                import numpy as np  # noqa: PLC0415
                info = torch.utils.data.get_worker_info()
                rng = np.random.default_rng([seed, info.id if info else 0])
                while True:
                    yield tuple(torch.from_numpy(np.ascontiguousarray(a)) for a in data.batch(rng, batch))

        return It()


# ------------------------------------------------------------------------------------------------ the job
def sha256_text(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def run(args) -> dict:
    import numpy as np  # noqa: PLC0415
    import torch  # noqa: PLC0415
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cfg = load_config(args.config)
    mc, chunk = cfg["model"], cfg["chunk"]
    smoke = bool(args.smoke)
    dev = torch.device("cpu" if smoke or not torch.cuda.is_available() else "cuda")
    torch.manual_seed(args.seed)
    torch.set_num_threads(int(os.environ.get("OMP_NUM_THREADS", "4")))
    log = (lambda s: print(s, flush=True))
    enc = vlanet.load_encoder(args.encoder)
    paths = sorted(str(p) for p in Path(args.episodes).rglob("*.npz"))
    tw = {k: float(v) for k, v in (x.split("=", 1) for x in (getattr(args, "task_weight", None) or []))}
    mode = getattr(args, "action_mode", None) or "delta"
    data = Episodes(paths, mc["cams"], chunk["horizon"], cfg["data"]["sources"], log, tw, mode)
    ncfg = vlanet.default_cfg(**{k: mc[k] for k in ("cams", "width", "layers", "expert_width", "flow_steps", "vision")},
                              px=int(enc["vit"]["px"]), patch=int(enc["vit"]["patch"]),
                              vit_width=int(enc["vit"]["width"]), vit_depth=int(enc["vit"]["depth"]),
                              vit_heads=int(enc["vit"]["heads"]), horizon=int(chunk["horizon"]),
                              text_dim=int(enc["word_vecs"].shape[1]), action_mode=mode)
    net = vlanet.build(ncfg, enc).to(dev)
    counts = vlanet.parameter_counts(net)
    log(json.dumps({"params": counts, "device": str(dev)}))
    words, wmask, unk = vlanet.text_batch(enc, data.texts, ncfg["instr_max"], dev)
    steps = 2 if smoke else int(mc["steps"])
    batch = 2 if smoke else int(mc["batch"])
    lr0, decay = float(mc["lr"]), float(mc["ema"])
    params = [p for p in net.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=lr0, weight_decay=0.01)
    ema = {k: v.detach().clone().float() for k, v in net.state_dict().items()}
    snorm, anorm = data.norm["state"], data.norm["action"]
    if smoke or args.workers == 0:
        rng = np.random.default_rng(args.seed)
        it = (tuple(torch.from_numpy(np.ascontiguousarray(a)) for a in data.batch(rng, batch)) for _ in iter(int, 1))
    else:
        loader = torch.utils.data.DataLoader(_Stream(data, batch, args.seed).make(), batch_size=None,
                                             num_workers=args.workers, pin_memory=dev.type == "cuda",
                                             prefetch_factor=4, persistent_workers=True)
        it = iter(loader)
    ac = (lambda: torch.autocast("cuda", dtype=torch.bfloat16)) if dev.type == "cuda" else __import__("contextlib").nullcontext
    warm = max(1, min(100, steps // 10))
    losses, recent, stopped = [], [], "steps"
    t_train = time.time()
    step_s = 0.0
    done = 0
    for step in range(1, steps + 1):
        elapsed = time.time() - T_START
        if args.deadline_s and elapsed + args.reserve_s + 2 * step_s > args.deadline_s:
            stopped = "deadline"
            break
        ts = time.time()
        ims, st, ti, act, rm = (x.to(dev, non_blocking=True) for x in next(it))
        ims = color_jitter(augment(ims))
        act = vlanet.normalize(vlanet.to_target(act.float(), st.float(), mode), anorm)
        st = vlanet.normalize(st.float(), snorm)
        net.train()
        with ac():
            loss = net.loss(ims, st, words[ti], wmask[ti], act, rm)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        lr = lr0 * min(step / warm, 1) * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * step / steps)))
        for g in opt.param_groups:
            g["lr"] = lr
        opt.step()
        with torch.no_grad():
            d = 0.0 if step == 1 else decay
            for k, v in net.state_dict().items():
                if v.dtype.is_floating_point:
                    ema[k].lerp_(v.detach().float(), 1 - d)
                else:
                    ema[k].copy_(v)
        recent.append(float(loss.item()) if (step % 10 == 0 or smoke or step == steps) else None)
        done = step
        dt = time.time() - ts
        step_s = dt if step_s == 0 else 0.95 * step_s + 0.05 * dt
        if step % 50 == 0 or step == steps or smoke:
            vals = [x for x in recent if x is not None]
            losses.append([step, round(float(np.mean(vals)) if vals else float(loss.item()), 5)])
            recent = []
            if step % 500 == 0 or smoke or step == steps:
                log(json.dumps({"step": step, "loss": losses[-1][1], "lr": round(lr, 7),
                                "steps_per_s": round(step / (time.time() - t_train), 2),
                                "elapsed_s": round(time.time() - T_START, 1),
                                "peak_gpu_mb": round(torch.cuda.max_memory_allocated() / 2**20) if dev.type == "cuda"
                                else None}))
    train_s = time.time() - t_train
    # ---- the EMA weights -> val loss on holdback episodes (never trained on)
    net.load_state_dict({k: v.to(net.state_dict()[k].dtype) for k, v in ema.items()})
    net.eval()
    val = None
    if data.val_eps:
        vr = np.random.default_rng(12345)
        g = torch.Generator(device="cpu").manual_seed(12345)
        vals = []
        with torch.no_grad():
            for _ in range(2 if smoke else 8):
                ims, st, ti, act, rm = (torch.from_numpy(np.ascontiguousarray(a)).to(dev)
                                        for a in data.batch(vr, batch, val=True))
                a = vlanet.normalize(vlanet.to_target(act.float(), st.float(), mode), anorm)
                noise = torch.randn(a.shape, generator=g).to(dev)
                t = (torch.rand(a.shape[0], generator=g).pow(2 / 3) * 0.999 + 0.001).to(dev)
                with ac():
                    vals.append(net.loss(ims, vlanet.normalize(st.float(), snorm), words[ti], wmask[ti], a, rm,
                                         noise=noise, t=t).item())
        val = round(float(np.mean(vals)), 5)
    metrics = {"format": "jh-vla-train-metrics/1", "steps": done, "steps_target": steps, "stopped": stopped,
               "batch": batch, "wall_s": round(time.time() - T_START, 1), "train_s": round(train_s, 1),
               "steps_per_s": round(done / train_s, 3) if train_s > 0 else None, "losses": losses,
               "final_loss": losses[-1][1] if losses else None, "val_loss": val, "params": counts,
               "data": {"episodes": len(data.eps), "holdback": len(data.val_eps), "samples": int(len(data.p)),
                        "by_source": data.by_source, "skipped": data.skipped, "instructions": data.texts,
                        "unknown_words": dict(zip(data.texts, unk))},
               "device": torch.cuda.get_device_name(0) if dev.type == "cuda" else "cpu", "config_sha256": sha256_text(cfg),
               "encoder_sha256": enc["sha256"], "smoke": smoke, "deadline_s": args.deadline_s}
    sha = vlanet.save_checkpoint(out / "ckpt.pt", net, ema, data.norm, enc["sha256"], chunk, metrics)
    metrics["ckpt_sha256"] = sha
    metrics["wall_s"] = round(time.time() - T_START, 1)
    tmp = out / ".metrics.json.tmp"
    tmp.write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    tmp.replace(out / "metrics.json")
    log(json.dumps({"done": True, "steps": done, "stopped": stopped, "final_loss": metrics["final_loss"],
                    "val_loss": val, "ckpt_sha256": sha, "wall_s": metrics["wall_s"]}))
    return metrics


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="train.py", description=__doc__.split("\n")[0])
    ap.add_argument("--episodes", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--encoder", required=True)
    ap.add_argument("--out", default="out")
    ap.add_argument("--deadline-s", type=float, default=0.0, help="wall seconds since the start; 0 = none")
    ap.add_argument("--reserve-s", type=float, default=60.0, help="kept for the val loss and the save")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--action-mode", choices=("delta", "absolute"), default="delta",
                    help="what the network predicts: target rows minus the state (default) or the rows as is")
    ap.add_argument("--task-weight", action="append", metavar="TASK=W",
                    help="multiply a task's sampling weight (direct runs; the job uses the config's sources only)")
    args = ap.parse_args(argv)
    run(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
