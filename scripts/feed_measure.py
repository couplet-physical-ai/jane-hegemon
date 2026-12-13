"""Measure a camera feed the same way on real and on our own frames (era2-feed, D99 note 10): noise against signal
level, edge spread, block artefacts, colour and tone, corner falloff. Prints one table row per frame set, so the real
cell's frames and ours can be compared again whenever the camera model changes.

    python3 scripts/feed_measure.py --name real-top-day --video real.mp4 --start 10 --frames 40 [--chain]
    python3 scripts/feed_measure.py --name sim-dressed --glob '/path/frames-*/**/*_top.jpg'
    python3 scripts/feed_measure.py --name x --npz frames.npz          # uint8 N x H x W x 3

--chain first puts every frame through the logging chain the canary and the night read (learning/novel/crystal.py
_log_frames: bicubic resize to a 256 px long side, JPEG quality 88), so frames of any size are compared as they are
seen. Temporal noise needs a video (pairs of frames two apart on static pixels); every other number works on single
frames. numpy + PIL (+ ffmpeg for --video) only. Keep OMP_NUM_THREADS=2 on the devbox.

Columns (luma Y = BT.601 of 8-bit RGB):
- `nsp@L`: spatial noise sigma (8-bit DN) in flat 8x8 blocks whose mean luma is near L (Immerkaer's operator on luma,
  the 30th percentile of flat blocks in that level band: real texture inflates it, so it is an upper bound on a clean
  render and close to the true noise on a camera frame). `nt@L`: temporal sigma from frame pairs (video only).
- `edge10-90`: median 10-90 % rise distance (px) across strong edges (a sharpness measure: larger = softer).
- `blk8`: mean |dY| across 8-px block boundaries over the mean inside blocks (1.00 = no 8x8 grid; MJPEG/JPEG > 1).
- `sat`, `colorful`: mean HSV saturation, Hasler-Suesstrunk colourfulness. `R/G`, `B/G`: grey-world cast.
- `clip`: share of pixels with any channel >= 250; `crush`: all channels <= 5. `Y1/Y50/Y99`: luma percentiles.
- `Ylin`: mean linear luminance (sRGB decoded, BT.709): what an average-metering auto exposure holds.
- `overshoot`: median edge overshoot + undershoot beyond the plateaus (fraction of the step: sharpening halos).
- `corner`: mean luma of the outer 10 % radius band over the inner 20 % (averaged over frames: scene-biased).
"""
from __future__ import annotations

import argparse
import glob
import io
import json
import subprocess
import sys

import numpy as np

LEVELS = (32, 64, 96, 128, 160, 200)


def luma(a: np.ndarray) -> np.ndarray:
    a = a.astype(np.float32)
    return 0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]


def log_chain(a: np.ndarray, side: int = 256, q: int = 88) -> np.ndarray:
    """crystal._log_frames: PIL resize to a `side` long side (PIL's default filter), JPEG q88, decoded again."""
    from PIL import Image
    im = Image.fromarray(a[..., :3].astype(np.uint8))
    s = float(side) / max(im.size)
    if s < 1:
        im = im.resize((max(1, int(im.size[0] * s)), max(1, int(im.size[1] * s))), Image.BICUBIC)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=q)
    b.seek(0)
    return np.asarray(Image.open(b).convert("RGB"))


def _conv3(y: np.ndarray, k: np.ndarray) -> np.ndarray:
    h, w = y.shape
    out = np.zeros((h - 2, w - 2), np.float32)
    for i in range(3):
        for j in range(3):
            if k[i, j]:
                out += k[i, j] * y[i:i + h - 2, j:j + w - 2]
    return out


IMMERKAER = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], np.float32)
SOBEL_X = np.array([[-1, 0, 1], [-2, 0, 2], [-1, 0, 1]], np.float32)


def block_noise(a: np.ndarray, bs: int = 8) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per 8x8 block: mean luma, Immerkaer sigma, mean gradient magnitude."""
    y = luma(a)
    r = np.abs(_conv3(y, IMMERKAER))
    gx = _conv3(y, SOBEL_X)
    gy = _conv3(y, SOBEL_X.T)
    g = np.hypot(gx, gy)
    yc = y[1:-1, 1:-1]
    h, w = r.shape
    h, w = h - h % bs, w - w % bs
    def blk(m):
        return m[:h, :w].reshape(h // bs, bs, w // bs, bs).mean(axis=(1, 3))
    sig = blk(r) * np.sqrt(np.pi / 2) / 6.0
    return blk(yc).ravel(), sig.ravel(), blk(g).ravel()


def spatial_noise(frames: list[np.ndarray]) -> dict:
    ys, ss, gs = [], [], []
    for a in frames:
        y, s, g = block_noise(a)
        ys.append(y), ss.append(s), gs.append(g)
    y, s, g = np.concatenate(ys), np.concatenate(ss), np.concatenate(gs)
    flat = g < np.percentile(g, 35)
    out = {}
    for L in LEVELS:
        m = flat & (np.abs(y - L) < 16) & (y > 6) & (y < 245)
        out[L] = (float(np.percentile(s[m], 30)), int(m.sum())) if m.sum() >= 20 else (float("nan"), int(m.sum()))
    return out


def box_mean(x: np.ndarray, r: int) -> np.ndarray:
    """(2r+1)^2 box mean with edge padding (cumulative sums)."""
    p = np.pad(x.astype(np.float64), r + 1, mode="edge")
    c = p.cumsum(0).cumsum(1)
    k = 2 * r + 1
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    h, w = x.shape
    return (s[:h, :w] / (k * k)).astype(np.float32)


def temporal_noise(pairs: list[tuple[np.ndarray, np.ndarray]]) -> dict:
    """sigma = std(Y1 - Y2) / sqrt(2) on static, flat pixels (|local mean diff| small, low gradient)."""
    lv, dv = [], []
    for a, b in pairs:
        ya, yb = luma(a), luma(b)
        d = ya - yb
        dm = box_mean(d, 4)
        gx = np.abs(np.diff(ya, axis=1, prepend=ya[:, :1])) + np.abs(np.diff(ya, axis=0, prepend=ya[:1]))
        m = (np.abs(dm) < 0.6) & (gx < 6) & (ya > 6) & (ya < 245)
        lv.append(((ya + yb) / 2)[m]), dv.append(d[m])
    lv, dv = np.concatenate(lv), np.concatenate(dv)
    out = {}
    for L in LEVELS:
        m = np.abs(lv - L) < 16
        if m.sum() < 500:
            out[L] = (float("nan"), int(m.sum()))
            continue
        x = dv[m]
        mad = np.median(np.abs(x - np.median(x))) * 1.4826 / np.sqrt(2)   # robust to residual motion
        out[L] = (float(mad), int(m.sum()))
    return out


def edge_spread(frames: list[np.ndarray], n_max: int = 400, overshoot: bool = False):
    """Median 10-90 % rise distance across strong straight-ish edges, sampled along the gradient (bilinear)."""
    rng = np.random.default_rng(0)
    widths, overs = [], []
    for a in frames:
        y = luma(a)
        gx, gy = _conv3(y, SOBEL_X) / 8, _conv3(y, SOBEL_X.T) / 8
        g = np.hypot(gx, gy)
        thr = np.percentile(g, 99.0)
        cand = np.argwhere(g > max(thr, 6.0))
        if len(cand) == 0:
            continue
        cand = cand[rng.permutation(len(cand))[:n_max]]
        H, W = y.shape
        ts = np.arange(-7, 7.01, 0.25)
        for (r, c) in cand:
            r1, c1 = r + 1, c + 1
            nx, ny = gx[r, c] / g[r, c], gy[r, c] / g[r, c]
            xs, ysp = c1 + ts * nx, r1 + ts * ny
            if xs.min() < 0 or ysp.min() < 0 or xs.max() > W - 2 or ysp.max() > H - 2:
                continue
            x0, y0 = np.floor(xs).astype(int), np.floor(ysp).astype(int)
            fx, fy = xs - x0, ysp - y0
            p = (y[y0, x0] * (1 - fx) * (1 - fy) + y[y0, x0 + 1] * fx * (1 - fy) + y[y0 + 1, x0] * (1 - fx) * fy
                 + y[y0 + 1, x0 + 1] * fx * fy)
            lo, hi = p[:6].mean(), p[-6:].mean()
            if hi - lo < 25:          # a real step, not texture
                continue
            q = (p - lo) / (hi - lo)
            if np.any(np.diff(q[12:-12]) < -0.12):   # not monotone in its core: a line or texture, not an edge
                continue
            overs.append(max(0.0, float(q[24:].max()) - 1.0) + max(0.0, -float(q[:33].min())))
            i10 = np.argmax(q >= 0.1)
            i90 = np.argmax(q >= 0.9)
            if i90 > i10:
                widths.append((i90 - i10) * 0.25)
    w = float(np.median(widths)) if widths else float("nan")
    if overshoot:
        return w, (float(np.median(overs)) if overs else float("nan"))
    return w


def blockiness(frames: list[np.ndarray]) -> float:
    r = []
    for a in frames:
        y = luma(a)
        dx = np.abs(np.diff(y, axis=1))
        w = dx.shape[1]
        b = dx[:, 7:w:8].mean()
        inner = np.delete(dx, np.s_[7:w:8], axis=1).mean()
        dy = np.abs(np.diff(y, axis=0))
        h = dy.shape[0]
        b2 = dy[7:h:8].mean()
        inner2 = np.delete(dy, np.s_[7:h:8], axis=0).mean()
        r.append(0.5 * (b / max(inner, 1e-6) + b2 / max(inner2, 1e-6)))
    return float(np.mean(r))


def colour(frames: list[np.ndarray]) -> dict:
    sat, cf, rg, bg, clip, crush, p1, p50, p99, cont, ylin = ([] for _ in range(11))
    for a in frames:
        f = a.astype(np.float32)
        mx, mn = f.max(axis=2), f.min(axis=2)
        sat.append(float(np.mean(np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0))))
        rgx, ybx = f[..., 0] - f[..., 1], 0.5 * (f[..., 0] + f[..., 1]) - f[..., 2]
        cf.append(float(np.hypot(rgx.std(), ybx.std()) + 0.3 * np.hypot(rgx.mean(), ybx.mean())))
        m = f.reshape(-1, 3).mean(axis=0)
        rg.append(m[0] / m[1]), bg.append(m[2] / m[1])
        clip.append(float((a.max(axis=2) >= 250).mean())), crush.append(float((a.max(axis=2) <= 5).mean()))
        y = luma(a)
        p1.append(np.percentile(y, 1)), p50.append(np.percentile(y, 50)), p99.append(np.percentile(y, 99))
        cont.append(float(y.std()))
        lin = np.where(f / 255 <= 0.04045, f / 255 / 12.92, ((f / 255 + 0.055) / 1.055) ** 2.4)
        ylin.append(float((0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]).mean()))
    M = lambda v: float(np.mean(v))  # noqa: E731
    return {"sat": M(sat), "colorful": M(cf), "R/G": M(rg), "B/G": M(bg), "clip": M(clip), "crush": M(crush),
            "Y1": M(p1), "Y50": M(p50), "Y99": M(p99), "rmsY": M(cont), "Ylin": M(ylin)}


def corner(frames: list[np.ndarray]) -> float:
    h, w = frames[0].shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    r = np.hypot((xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2)) / np.sqrt(2)
    acc = np.zeros((h, w), np.float64)
    for a in frames:
        if a.shape[:2] == (h, w):
            acc += luma(a)
    return float(acc[r > 0.9].mean() / max(acc[r < 0.2].mean(), 1e-6))


def video_frames(path: str, start: float, n: int, step: int) -> list[np.ndarray]:
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                            "-of", "json", path], capture_output=True, text=True, timeout=60)
    st = json.loads(probe.stdout)["streams"][0]
    w, h = st["width"], st["height"]
    p = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-i", path, "-frames:v", str(n * step),
                        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=600)
    a = np.frombuffer(p.stdout, np.uint8)
    k = a.size // (w * h * 3)
    return list(a[:k * w * h * 3].reshape(k, h, w, 3))


def measure(frames: list[np.ndarray], pairs: list | None = None) -> dict:
    out = {"n": len(frames), "size": f"{frames[0].shape[1]}x{frames[0].shape[0]}"}
    out["nsp"] = spatial_noise(frames)
    if pairs:
        out["nt"] = temporal_noise(pairs)
    out["edge10-90"], out["overshoot"] = edge_spread(frames, overshoot=True)
    out["blk8"] = blockiness(frames)
    out.update(colour(frames))
    out["corner"] = corner(frames)
    return out


def row(name: str, m: dict) -> str:
    f = lambda v: "nan" if v != v else f"{v:.2f}"  # noqa: E731
    nsp = " ".join(f"{L}:{f(m['nsp'][L][0])}" for L in LEVELS)
    nt = " ".join(f"{L}:{f(m['nt'][L][0])}" for L in LEVELS) if "nt" in m else "-"
    return (f"| {name} | {m['n']} {m['size']} | {nsp} | {nt} | {f(m['edge10-90'])} | {m['blk8']:.3f} | {m['sat']:.3f} | "
            f"{m['colorful']:.1f} | {m['R/G']:.3f} | {m['B/G']:.3f} | {m['clip']:.4f} | {m['crush']:.4f} | "
            f"{m['Y1']:.0f}/{m['Y50']:.0f}/{m['Y99']:.0f} | {m['rmsY']:.1f} | {m['Ylin']:.3f} | {m['corner']:.3f} | {f(m['overshoot'])} |")


HEADER = ("| set | n size | nsp (spatial sigma DN @ luma) | nt (temporal sigma DN @ luma) | edge10-90 px | blk8 | sat | "
          "colorful | R/G | B/G | clip | crush | Y1/Y50/Y99 | rmsY | Ylin | corner | overshoot |\n|" + "---|" * 17)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", required=True)
    ap.add_argument("--video")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--frames", type=int, default=30)
    ap.add_argument("--step", type=int, default=10, help="video: take every step-th frame (pairs use frame+2)")
    ap.add_argument("--glob")
    ap.add_argument("--npz")
    ap.add_argument("--chain", action="store_true", help="put frames through the 256 px / q88 logging chain first")
    ap.add_argument("--json", help="also write the numbers here")
    ap.add_argument("--header", action="store_true")
    a = ap.parse_args(argv)
    pairs = None
    if a.video:
        raw = video_frames(a.video, a.start, a.frames, a.step)
        frames = raw[::a.step]
        pairs = [(raw[i], raw[i + 2]) for i in range(0, len(raw) - 2, a.step)]
    elif a.glob:
        from PIL import Image
        if a.glob.startswith("@"):   # @file: one path per line
            files = [x.strip() for x in open(a.glob[1:]) if x.strip()]
        else:
            files = sorted(glob.glob(a.glob, recursive=True))
        if not files:
            print(f"no files for {a.glob}", file=sys.stderr)
            return 2
        frames = [np.asarray(Image.open(f).convert("RGB")) for f in files[: max(a.frames, 1) * 50]]
    elif a.npz:
        frames = list(np.load(a.npz)["frames"])
    else:
        ap.error("--video, --glob or --npz")
    if a.chain:
        frames = [log_chain(x) for x in frames]
        if pairs:
            pairs = [(log_chain(x), log_chain(y)) for x, y in pairs]
    m = measure(frames, pairs)
    if a.header:
        print(HEADER)
    print(row(a.name, m))
    if a.json:
        with open(a.json, "w") as fh:
            json.dump({"name": a.name, **{k: (v if not isinstance(v, dict) else {str(kk): vv for kk, vv in v.items()})
                                          for k, v in m.items()}}, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
