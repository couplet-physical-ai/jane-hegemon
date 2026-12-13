"""Offline eval of a hand-skill checkpoint (D59) on held-back TRAIN episodes (the archive's `holdback` ones, or any
lineage-3-free fixture): never dev, guard, held-out or first-time material.

    python3 -m vla.evaluate --ckpt ckpt.pt --encoder encoder.pt --episodes DIR [--device cuda] [--out eval.json]

1. action error: the policy's chunk (Policy.chunk: the runtime path, preprocessing included) vs the recorded targets,
   per bench14 column; joints as mean |error| in rad, fingers in mm, over the executed rows (chunk.execute, 5) and
   all `horizon` (16) rows; only rows the episode marks as targets.
2. chunk latency at batch 1 (Policy.last_ms: preprocessing + flow steps, synchronised): the runtime path (prefix
   cache, one CUDA graph on a GPU), the cached path in eager mode, and without the prefix cache: p50 / p95 ms.
3. the kappa-style nearest-neighbour check (Scale AI Labs, "Measuring Robot Data Diversity"): clips (windows of
   `clip_obs` observations) of the held-back episodes embedded (a) vision-only (the frozen encoder ViT, pooled over
   tokens, cameras and frames) and (b) by the model's prefix (vision + language + state, pooled); each clip's nearest
   neighbour (cosine, other episodes only) -> Cohen's kappa between a clip's label and its neighbour's, by scene and
   by verb (and lighting, condition, task) -> do the embeddings cluster by scene or by verb?
4. `make_embed_fn(encoder_path)`: pooled frozen-ViT features of a clip's frames (the data worker's Vendi).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from floor import vlaio, vlanet  # noqa: E402

FINGERS = (0, 7)                     # bench14: per arm finger_joint1 (m) first, then joint1..6 (rad); left, right
JOINTS = tuple(i for i in range(14) if i not in FINGERS)
COLS = ["finger_l", *[f"l_j{i}" for i in range(1, 7)], "finger_r", *[f"r_j{i}" for i in range(1, 7)]]
LABELS = ("scene", "verb", "lighting", "condition", "task")


def holdback_episodes(root, holdback_only: bool = True) -> list[dict]:
    """The eval episodes under `root`: train-split files; with holdback_only, only `holdback: true` ones."""
    out = []
    for p in sorted(Path(root).rglob("*.npz")):
        ep = vlaio.read_episode(p)
        m = ep["meta"]
        if m.get("split") != "train" or (holdback_only and not m.get("holdback")):
            continue
        ep["path"] = str(p)
        out.append(ep)
    return out


def _target(ep: dict, r: int, horizon: int):
    import numpy as np  # noqa: PLC0415
    T = ep["action"].shape[0]
    rows = np.minimum(np.arange(r, r + horizon), T - 1)
    return ep["action"][rows], ep["target_mask"][rows].astype(bool)


def _images(ep: dict, cams, i: int) -> dict:
    return {c: vlaio.decode(ep, c, i) for c in cams}


def action_error(pol, eps: list[dict], per_ep: int = 8) -> dict:
    import numpy as np  # noqa: PLC0415
    H, E = pol.horizon, pol.execute
    err_all, err_exe, hold_all, hold_exe = [], [], [], []
    n = 0
    for ep in eps:
        nobs = len(ep["obs_idx"])
        for i in np.unique(np.linspace(0, nobs - 1, min(per_ep, nobs)).round().astype(int)):
            r = int(ep["obs_idx"][i])
            tgt, mask = _target(ep, r, H)
            if not mask.any():
                continue
            pred = pol.chunk(_images(ep, pol.cams, int(i)), ep["state"][r], ep["meta"].get("instruction", ""))
            e = np.abs(pred - tgt)
            err_all.append(np.where(mask[:, None], e, np.nan))
            err_exe.append(np.where(mask[:E, None], e[:E], np.nan))
            h = np.abs(ep["state"][r][None, :] - tgt)          # baseline: hold the current pose
            hold_all.append(np.where(mask[:, None], h, np.nan))
            hold_exe.append(np.where(mask[:E, None], h[:E], np.nan))
            n += 1
    if not n:
        return {"chunks": 0}
    a, x = np.concatenate(err_all), np.concatenate(err_exe)

    def summ(e):
        col = np.nanmean(e, axis=0)
        return {"joints_rad": round(float(np.nanmean(e[:, list(JOINTS)])), 5),
                "fingers_mm": round(float(np.nanmean(e[:, list(FINGERS)]) * 1000), 3),
                "per_col": {c: round(float(v * (1000 if k in FINGERS else 1)), 5) for k, (c, v) in
                            enumerate(zip(COLS, col))}}
    hx, ha = summ(np.concatenate(hold_exe)), summ(np.concatenate(hold_all))
    return {"chunks": n, "episodes": len(eps), "executed": {"rows": E, **summ(x)}, "all": {"rows": H, **summ(a)},
            "hold_baseline": {"executed": {k: hx[k] for k in ("joints_rad", "fingers_mm")},
                              "all": {k: ha[k] for k in ("joints_rad", "fingers_mm")}},
            "units": "joints rad, fingers mm"}


def latency(pol, ep: dict, n: int = 50, warm: int = 5) -> dict:
    import numpy as np  # noqa: PLC0415
    ims = _images(ep, pol.cams, 0)
    st, text = ep["state"][int(ep["obs_idx"][0])], ep["meta"].get("instruction", "")
    out = {}
    graph = pol.use_graph
    for name, cached, g in (("cached", True, graph), ("cached_eager", True, False), ("uncached", False, False)):
        if name == "cached_eager" and not graph:
            continue
        pol.use_graph = g
        ms = []
        for k in range(warm + n):
            pol.chunk(ims, st, text, cached=cached)
            if k >= warm:
                ms.append(pol.last_ms())
        out[name] = {"p50_ms": round(float(np.percentile(ms, 50)), 2), "p95_ms": round(float(np.percentile(ms, 95)), 2),
                     "n": n}
    pol.use_graph = graph
    out["cuda_graph"] = bool(graph and pol.graph_error is None)
    out["graph_error"] = pol.graph_error
    out["device"] = str(pol.device)
    out["flow_steps"] = pol.flow_steps
    return out


# ------------------------------------------------------------------------------------------------ embeddings, kappa
def _vit(encoder: dict, device: str):
    """The frozen encoder ViT (the asset's weights, not a checkpoint's fine-tuned copy), eval mode."""
    v = encoder["vit"]
    net = vlanet.classes()["ViT"](int(v["px"]), int(v["patch"]), int(v["width"]), int(v["depth"]), int(v["heads"]))
    net.load_state_dict({k: t.float() for k, t in encoder["vit_state"].items()})
    return net.to(device).eval()


def make_embed_fn(encoder_path: str, device: str = "cuda", want_sha256: str | None = None):
    """-> fn(frames: list of uint8 HxWx3) -> float32 [192]: the frozen ViT's tokens mean-pooled per frame, then over
    the frames, L2-normalised (a clip's embedding for a Vendi score)."""
    import numpy as np  # noqa: PLC0415
    import torch  # noqa: PLC0415
    enc = vlanet.load_encoder(encoder_path, want_sha256)
    vit, px = _vit(enc, device), int(enc["vit"]["px"])

    def embed(frames) -> "np.ndarray":
        x = np.stack([vlaio.resize(f, px) for f in frames])
        t = torch.from_numpy(np.ascontiguousarray(x)).permute(0, 3, 1, 2).to(device)
        with torch.no_grad():
            f = torch.cat([vit(t[i:i + 256]).mean(1) for i in range(0, len(t), 256)]).mean(0)
        return (f / f.norm().clamp(min=1e-8)).float().cpu().numpy()
    return embed


def clips(eps: list[dict], clip_obs: int = 8, per_ep: int = 4) -> list[tuple]:
    """(episode index, [observation indices]) windows, evenly spread over each episode."""
    import numpy as np  # noqa: PLC0415
    out = []
    for k, ep in enumerate(eps):
        n = len(ep["obs_idx"])
        if n < clip_obs:
            continue
        for s in np.unique(np.linspace(0, n - clip_obs, min(per_ep, n - clip_obs + 1)).round().astype(int)):
            out.append((k, list(range(int(s), int(s) + clip_obs))))
    return out


def clip_embeddings(pol, eps: list[dict], cl: list[tuple], vit) -> tuple:
    """(vision-only [N, 192], prefix [N, width]) per clip."""
    import numpy as np  # noqa: PLC0415
    import torch  # noqa: PLC0415
    vis, pre = [], []
    for k, idx in cl:
        ep = eps[k]
        fv, fp = [], []
        for i in idx:
            im, st, w, m = pol.inputs(_images(ep, pol.cams, i), ep["state"][int(ep["obs_idx"][i])],
                                      ep["meta"].get("instruction", ""))
            with torch.no_grad():
                fv.append(vit(im[0]).mean(1).mean(0).float())
                fp.append(pol.net.prefix_features(im, st, w, m)[0].float())
        vis.append(torch.stack(fv).mean(0).cpu().numpy())
        pre.append(torch.stack(fp).mean(0).cpu().numpy())
    return np.stack(vis), np.stack(pre)


def nn_kappa(emb, labels: list, groups: list) -> dict:
    """1-NN (cosine; neighbours from other groups only) label agreement as Cohen's kappa (observed agreement vs the
    agreement expected from the label marginals). None when there is one label value."""
    import numpy as np  # noqa: PLC0415
    x = np.asarray(emb, dtype=np.float64)
    x = x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)
    sim = x @ x.T
    g = np.asarray(groups)
    sim[g[:, None] == g[None, :]] = -np.inf
    nn = sim.argmax(1)
    lab = np.asarray([str(v) for v in labels])
    vals = sorted(set(lab))
    if len(vals) < 2:
        return {"kappa": None, "values": vals, "agree": 1.0}
    a, b = lab, lab[nn]
    po = float((a == b).mean())
    pe = float(sum((a == v).mean() * (b == v).mean() for v in vals))
    return {"kappa": round((po - pe) / (1 - pe), 4) if pe < 1 else None, "agree": round(po, 4),
            "chance": round(pe, 4), "values": len(vals)}


def kappa_report(pol, eps: list[dict], clip_obs: int = 8, per_ep: int = 4) -> dict:
    cl = clips(eps, clip_obs, per_ep)
    if len(cl) < 4:
        return {"clips": len(cl)}
    vit = _vit(pol.encoder, pol.device)
    vis, pre = clip_embeddings(pol, eps, cl, vit)
    groups = [k for k, _ in cl]
    out = {"clips": len(cl), "episodes": len({k for k, _ in cl}), "clip_obs": clip_obs}
    for name, emb in (("vision", vis), ("prefix", pre)):
        out[name] = {lab: nn_kappa(emb, [eps[k]["meta"].get(lab) for k, _ in cl], groups) for lab in LABELS}
    for name in ("vision", "prefix"):
        out[name]["clusters_by"] = clusters_by(out[name]["scene"]["kappa"], out[name]["verb"]["kappa"])
    return out


def clusters_by(scene, verb) -> str:
    """Which label the embedding's nearest neighbours agree on more (kappa); says so when a label has one value."""
    if scene is None and verb is None:
        return "n/a (one scene and one verb)"
    if scene is None:
        return "verb (scene not testable: one scene value)"
    if verb is None:
        return "scene (verb not testable: one verb value)"
    return "verb" if verb > scene else "scene"


def evaluate(ckpt: str, encoder: str, episodes: str, device: str = "cuda", per_ep: int = 8,
             holdback_only: bool = True) -> dict:
    t0 = time.time()
    pol = vlanet.load_policy(ckpt, encoder, device)
    eps = holdback_episodes(episodes, holdback_only)
    if not eps:
        raise SystemExit(f"no eval episodes under {episodes}")
    rep = {"ckpt_sha256": vlanet.sha256_file(ckpt), "encoder_sha256": pol.encoder["sha256"], "params": pol.params,
           "eval_episodes": len(eps), "by_task": {}}
    for ep in eps:
        t = ep["meta"].get("task")
        rep["by_task"][t] = rep["by_task"].get(t, 0) + 1
    rep["action_error"] = action_error(pol, eps, per_ep)
    rep["latency"] = latency(pol, eps[0])
    rep["kappa"] = kappa_report(pol, eps)
    rep["wall_s"] = round(time.time() - t0, 1)
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="vla.evaluate")
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--encoder", required=True)
    ap.add_argument("--episodes", required=True)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--per-ep", type=int, default=8)
    ap.add_argument("--all-train", action="store_true", help="every train episode, not only holdback (fixtures)")
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    rep = evaluate(a.ckpt, a.encoder, a.episodes, a.device, a.per_ep, not a.all_train)
    s = json.dumps(rep, indent=1, sort_keys=True)
    if a.out:
        Path(a.out).write_text(s + "\n")
    print(s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
