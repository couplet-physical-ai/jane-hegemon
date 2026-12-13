"""The pinned frozen image encoder for training-data diversity (D60): DINOv2-small (ViT-S/14, 384-d), in plain torch.

Runs on the GPU box as a pre-step of every night GPU training job (night.gpu BoxRunner, inside the same bubblewrap
sandbox as the job: no network, read-only), and anywhere else a training job wants a Vendi score over its pictures
(the VLA job, D59). Needs only torch, numpy and PIL; the weights are an instrument asset pinned by sha256:

    /data/jane-hegemon/models/encoders/dinov2-small/weights.npz     (WEIGHTS_SHA256; never edited, never retrained)
    /data/jane-hegemon/models/encoders/dinov2-small/encoder.json    (source revision, the safetensors' sha256, recipe)

    python3 embed.py --enc DIR --root /work/shiftlogs [--max 512] [--vectors-out F.npz]
        -> one JSON line: frames and clips embedded, Vendi over the frames (centred and raw cosine), Vendi over the
           clips (one mean vector per first-level folder = one work order), the encoder's sha256, device, seconds

    python3 -m night.embed convert --safetensors model.safetensors --out DIR   (devbox, once: HF weights -> npz)

Recipe (fixed): RGB, shorter side resized to 256 (bicubic), centre crop 224, ImageNet mean/std; the CLS token after the
final layer norm (HF Dinov2Model pooler_output). Position embeddings are interpolated once to the 16 x 16 grid at
conversion (bicubic, as HF does) and stored, so the box never re-interpolates. Frames: the top camera's pictures
(`*_top.*`) when a folder has any, else every picture; at most --max, spread evenly over the clips (round-robin over
folders, each folder's frames in name order, evenly spaced).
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

NAME = "dinov2-small"
SOURCE = "facebook/dinov2-small@ed25f3a31f01632728cabb09d1542f84ab7b0056"
WEIGHTS_SHA256 = "355206ce962e4a43dcc4b892d48f2dd0cde391066eede9cb800ab3d854962aca"   # load() refuses any other file
ASSET_DIR = Path(os.environ.get("JH_ENCODER_DIR", "/data/jane-hegemon/models/encoders/dinov2-small"))
SIZE, RESIZE, PATCH, DIM, HEADS, LAYERS, EPS = 224, 256, 14, 384, 6, 12, 1e-6
MEAN, STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)
IMG_EXT = (".jpg", ".jpeg", ".png")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------------------------------------ the model
class Encoder:
    """DINOv2-small forward pass from a weights.npz (HF Dinov2Model parameter names)."""

    def __init__(self, w: dict, device: str = "cpu"):
        import torch
        self.torch = torch
        self.dev = device
        self.w = {k: torch.from_numpy(v).to(device) for k, v in w.items()}

    @classmethod
    def load(cls, enc_dir: Path | str = ASSET_DIR, device: str | None = None, pin: str | None = None) -> "Encoder":
        import numpy as np
        import torch
        p = Path(enc_dir) / "weights.npz"
        want = pin or WEIGHTS_SHA256
        got = sha256_file(p)
        if want != "PIN" and got != want:
            raise ValueError(f"{p}: sha256 {got[:16]} is not the pinned encoder {want[:16]}")
        with np.load(p, allow_pickle=False) as z:
            w = {k: z[k].astype(np.float32) for k in z.files}
        dev = device or ("cuda" if torch.cuda.is_available() else "cpu")
        e = cls(w, dev)
        e.sha256 = got
        return e

    def forward(self, x):
        """x: (B, 3, 224, 224) normalised -> (B, 384) CLS features."""
        torch, F, w = self.torch, self.torch.nn.functional, self.w
        b = x.shape[0]
        h = F.conv2d(x, w["embeddings.patch_embeddings.projection.weight"],
                     w["embeddings.patch_embeddings.projection.bias"], stride=PATCH)
        h = h.flatten(2).transpose(1, 2)
        cls = w["embeddings.cls_token"].expand(b, -1, -1)
        h = torch.cat([cls, h], dim=1) + w["embeddings.position_embeddings_224"]
        hd = DIM // HEADS
        for i in range(LAYERS):
            p = f"encoder.layer.{i}."
            r = h
            y = F.layer_norm(h, (DIM,), w[p + "norm1.weight"], w[p + "norm1.bias"], EPS)
            q, k, v = (F.linear(y, w[p + f"attention.attention.{n}.weight"], w[p + f"attention.attention.{n}.bias"])
                       .view(b, -1, HEADS, hd).transpose(1, 2) for n in ("query", "key", "value"))
            a = torch.softmax((q @ k.transpose(-1, -2)) / math.sqrt(hd), dim=-1) @ v
            a = a.transpose(1, 2).reshape(b, -1, DIM)
            a = F.linear(a, w[p + "attention.output.dense.weight"], w[p + "attention.output.dense.bias"])
            h = r + a * w[p + "layer_scale1.lambda1"]
            r = h
            y = F.layer_norm(h, (DIM,), w[p + "norm2.weight"], w[p + "norm2.bias"], EPS)
            y = F.linear(F.gelu(F.linear(y, w[p + "mlp.fc1.weight"], w[p + "mlp.fc1.bias"])),
                         w[p + "mlp.fc2.weight"], w[p + "mlp.fc2.bias"])
            h = r + y * w[p + "layer_scale2.lambda1"]
        h = F.layer_norm(h, (DIM,), w["layernorm.weight"], w["layernorm.bias"], EPS)
        return h[:, 0]

    def embed(self, paths: list, batch: int = 32):
        """Image files -> (n, 384) float32 numpy array (unreadable files are skipped; -> (vectors, kept paths))."""
        import numpy as np
        torch = self.torch
        out, kept = [], []
        with torch.no_grad():
            for i in range(0, len(paths), batch):
                xs, ps = [], []
                for p in paths[i:i + batch]:
                    try:
                        xs.append(preprocess(p))
                        ps.append(p)
                    except (OSError, ValueError):
                        continue
                if not xs:
                    continue
                x = torch.from_numpy(np.stack(xs)).to(self.dev)
                out.append(self.forward(x).float().cpu().numpy())
                kept += ps
        return (np.concatenate(out) if out else np.zeros((0, DIM), np.float32)), kept


def preprocess(path) -> "object":
    """-> (3, 224, 224) float32 numpy, normalised."""
    import numpy as np
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGB")
        w, h = im.size
        s = RESIZE / min(w, h)
        im = im.resize((max(RESIZE, round(w * s)), max(RESIZE, round(h * s))), Image.BICUBIC)
        w, h = im.size
        l, t = (w - SIZE) // 2, (h - SIZE) // 2
        im = im.crop((l, t, l + SIZE, t + SIZE))
        a = np.asarray(im, dtype=np.float32) / 255.0
    a = (a - np.array(MEAN, np.float32)) / np.array(STD, np.float32)
    return a.transpose(2, 0, 1).copy()


# ------------------------------------------------------------------------------------------------ frames
def pick_frames(root: Path, max_n: int = 512) -> list[tuple[str, Path]]:
    """-> [(clip, path)]: the top camera's pictures (else all) of every first-level folder, at most max_n spread
    evenly over the folders (round-robin) and within a folder (evenly spaced, name order)."""
    root = Path(root)
    per = {}
    for d in sorted(x for x in root.iterdir() if x.is_dir() and not x.is_symlink()):
        imgs = sorted(p for p in d.rglob("*") if p.is_file() and not p.is_symlink() and p.suffix.lower() in IMG_EXT)
        top = [p for p in imgs if "_top." in p.name]
        if top or imgs:
            per[d.name] = top or imgs
    if not per:
        return []
    quota = {k: 0 for k in per}
    left = max_n
    while left > 0 and any(quota[k] < len(v) for k, v in per.items()):
        for k in sorted(per):
            if left > 0 and quota[k] < len(per[k]):
                quota[k] += 1
                left -= 1
    out = []
    for k in sorted(per):
        v, q = per[k], quota[k]
        idx = sorted({min(len(v) - 1, int((j + 0.5) * len(v) / q)) for j in range(q)}) if q else []
        out += [(k, v[i]) for i in idx]
    return out


def measure_frames(enc: Encoder, root: Path, max_n: int = 512, vectors_out: Path | None = None) -> dict:
    """Embed the picked frames and score them (night.diversity.vendi). -> the JSON-able result."""
    import numpy as np
    try:
        from night.diversity import vendi
    except ImportError:              # on the box: diversity.py sits next to this file
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from diversity import vendi
    t0 = time.time()
    picked = pick_frames(root, max_n)
    vec, kept = enc.embed([p for _, p in picked])
    clip_of = {p: c for c, p in picked}
    clips = sorted({clip_of[p] for p in kept})
    cv = np.stack([vec[[i for i, p in enumerate(kept) if clip_of[p] == c]].mean(axis=0) for c in clips]) \
        if clips else np.zeros((0, DIM), np.float32)
    if vectors_out is not None:
        np.savez_compressed(vectors_out, vectors=vec.astype(np.float16),
                            clips=np.array([clip_of[p] for p in kept]))
    return {"encoder": NAME, "encoder_sha256": getattr(enc, "sha256", None), "device": enc.dev,
            "frames": int(len(kept)), "clips": len(clips),
            "vendi_frames": round(vendi(vec, center=True), 3) if len(kept) else None,
            "vendi_frames_raw": round(vendi(vec, center=False), 3) if len(kept) else None,
            "vendi_clips": round(vendi(cv, center=True), 3) if len(clips) > 1 else (1.0 if clips else None),
            "s": round(time.time() - t0, 2)}


# ------------------------------------------------------------------------------------------------ conversion
def convert(safetensors: Path, out: Path, source: str = SOURCE) -> dict:
    """HF facebook/dinov2-small model.safetensors -> out/weights.npz (+ the 224 position embeddings) and
    out/encoder.json. Devbox only (needs the safetensors package)."""
    import numpy as np
    import torch
    from safetensors.torch import load_file
    sd = load_file(str(safetensors))
    w = {k: v.float() for k, v in sd.items() if k != "embeddings.mask_token"}
    pos = w["embeddings.position_embeddings"]
    n = int(round((pos.shape[1] - 1) ** 0.5))
    g = SIZE // PATCH
    pp = pos[:, 1:].reshape(1, n, n, DIM).permute(0, 3, 1, 2)
    pp = torch.nn.functional.interpolate(pp, size=(g, g), mode="bicubic", align_corners=False)
    w["embeddings.position_embeddings_224"] = torch.cat([pos[:, :1], pp.permute(0, 2, 3, 1).reshape(1, g * g, DIM)], 1)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    tmp = out / "weights.tmp.npz"
    np.savez(tmp, **{k: v.numpy() for k, v in sorted(w.items())})
    tmp.replace(out / "weights.npz")
    meta = {"name": NAME, "source": source, "safetensors_sha256": sha256_file(Path(safetensors)),
            "weights": "weights.npz", "weights_sha256": sha256_file(out / "weights.npz"),
            "recipe": {"size": SIZE, "resize_shorter": RESIZE, "crop": "centre", "mean": MEAN, "std": STD,
                       "feature": "CLS after the final layer norm (pooler_output)", "dim": DIM},
            "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    (out / "encoder.json").write_text(json.dumps(meta, indent=1) + "\n")
    return meta


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["convert"]:
        ap = argparse.ArgumentParser(prog="embed convert")
        ap.add_argument("--safetensors", required=True)
        ap.add_argument("--out", default=str(ASSET_DIR))
        a = ap.parse_args(argv[1:])
        print(json.dumps(convert(Path(a.safetensors), Path(a.out))))
        return 0
    ap = argparse.ArgumentParser(prog="embed")
    ap.add_argument("--enc", default=str(ASSET_DIR))
    ap.add_argument("--root", required=True)
    ap.add_argument("--max", type=int, default=512)
    ap.add_argument("--pin", default=None)
    ap.add_argument("--vectors-out", default=None)
    a = ap.parse_args(argv)
    t0 = time.time()
    try:
        enc = Encoder.load(a.enc, pin=a.pin)
        res = measure_frames(enc, Path(a.root), a.max, Path(a.vectors_out) if a.vectors_out else None)
        res["wall_s"] = round(time.time() - t0, 2)
    except Exception as e:  # noqa: BLE001 - measurement only: one line saying why, never a crash of the job
        res = {"encoder": NAME, "error": f"{type(e).__name__}: {e}"[:300]}
    print("DIVERSITY " + json.dumps(res), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
