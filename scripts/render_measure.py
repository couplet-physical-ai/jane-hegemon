"""Scene-level statistics of a camera's frames that the feed model does not explain: light, shadow, shading,
highlights, texture by spatial band, colour within surfaces, light colour mix, exposure over time (era2-render,
D99 note 20). The same numbers on real recordings and on our renders, so the render can be compared with real
footage whenever it changes. Complements scripts/feed_measure.py (noise, edges, blocks, colour cast, tone).

    python3 scripts/render_measure.py --name real-top-day --video real.mp4 --start 10 --frames 40 --step 45 [--chain]
    python3 scripts/render_measure.py --name ours-top --glob '/path/**/*_top.jpg' [--chain]
    python3 scripts/render_measure.py --name x --exposure-trace real.mp4 --start 0 --seconds 20

--av1 first puts our 640 px frames through the public recordings' encode (SVT-AV1 crf 30), so that like is compared
with like. Every frame is then put through the logging chain (--chain: 256 px long side, JPEG q88, as the canary and the night
see frames), so frames of any size are compared at one scale. Statistics (luma Y = BT.601 of 8-bit RGB; L = linear
luminance, sRGB decoded, BT.709), per frame then median and 10-90 % range over the set:

- `Y5/Y50/Y95`: luma percentiles. `L50`: median linear luminance (what a centre/median AE holds).
- `DR`: dynamic range in stops, log2(L99 / L1) (L floored at 1/4096; tone, not exposure: invariant to a gain).
- `deep`: share of pixels more than 3 stops below the frame's median L (deep shadow, gain-invariant).
- `clip`: share of pixels with any channel >= 250. `crush`: all channels <= 5.
- `shoulder`: pixels with a channel >= 250 over pixels whose brightest channel is 225-249: a sensor clips hard (many at
  the top, few just below), a filmic tone curve rolls highlights off (many just below the top, few clipped).
- `glints`, `glint_px`: specular highlights: connected regions of Y >= 245 smaller than 0.5 % of the frame (count per
  frame and median size in px at 256 px).
- `b1..b6`: RMS of log2 L in difference-of-Gaussian bands sigma 0.5-1, 1-2, 2-4, 4-8, 8-16, 16-32 px (at 256 px):
  fine texture (b1-b2), part-scale shading and shadow edges (b3-b4), illumination over the bench and room (b5-b6).
  Gain-invariant (log). Clipped and crushed pixels are excluded from the band weights.
- `chroma_in`: median over flat 8x8 blocks (luma gradient in the lowest third) of the std of log(R/G) and log(B/G)
  inside the block (colour variation within a nominally uniform surface).
- `mix`: spatial std of the 32-px block means of log(R/G) and log(B/G) over near-neutral blocks (saturation < 0.25):
  how much the light's colour changes across the frame (one light colour = small).
- `shadow_edges`, `shadow_w`: luminance edges across which the colour stays the same (|d log(R/G)|, |d log(B/G)| <
  0.04) and L drops by at least 1.5x: shadow or shading boundaries on one material. Count per 10^4 px and median
  10-90 % width in px (soft = wide).
--exposure-trace: per-frame median and mean L over consecutive frames of a video, with the frame-to-frame change of
the scene (mean |dY| of a 64 px thumbnail): auto exposure hunting shows as gain swings without scene change.
numpy + PIL (+ ffmpeg for --video). Keep OMP_NUM_THREADS=2 on the devbox.
"""
from __future__ import annotations

import argparse
import glob
import io
import json
import subprocess
import sys

import numpy as np
from PIL import Image


def srgb_to_lin(a: np.ndarray) -> np.ndarray:
    a = a.astype(np.float32) / 255.0
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def lum(a: np.ndarray) -> np.ndarray:
    l = srgb_to_lin(a)
    return 0.2126 * l[..., 0] + 0.7152 * l[..., 1] + 0.0722 * l[..., 2]


def luma(a: np.ndarray) -> np.ndarray:
    a = a.astype(np.float32)
    return 0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]


def log_chain(a: np.ndarray, side: int = 256, q: int = 88) -> np.ndarray:
    im = Image.fromarray(a)
    w, h = im.size
    s = side / max(w, h)
    im = im.resize((max(1, round(w * s)), max(1, round(h * s))), Image.BICUBIC)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=q)
    return np.asarray(Image.open(io.BytesIO(b.getvalue())).convert("RGB"))


def av1(a: np.ndarray) -> np.ndarray:
    """One frame through the public recordings' video encode (LeRobot: SVT-AV1 preset 12, crf 30, yuv420p), decoded."""
    h, w = a.shape[:2]
    enc = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", "30",
                          "-i", "-", "-c:v", "libsvtav1", "-preset", "12", "-crf", "30", "-g", "2", "-pix_fmt", "yuv420p",
                          "-f", "ivf", "-"], input=np.ascontiguousarray(a[..., :3]).tobytes(), capture_output=True,
                         timeout=120).stdout
    dec = subprocess.run(["ffmpeg", "-v", "error", "-f", "ivf", "-i", "-", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         input=enc, capture_output=True, timeout=120).stdout
    return np.frombuffer(dec, np.uint8)[:h * w * 3].reshape(h, w, 3)


def gauss(x: np.ndarray, s: float) -> np.ndarray:
    """Separable Gaussian blur, reflect padding."""
    r = max(1, int(3 * s + 0.5))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / s) ** 2)
    k /= k.sum()
    p = np.pad(x, ((r, r), (0, 0)), mode="reflect")
    y = sum(k[i] * p[i:i + x.shape[0]] for i in range(2 * r + 1))
    p = np.pad(y, ((0, 0), (r, r)), mode="reflect")
    return sum(k[i] * p[:, i:i + x.shape[1]] for i in range(2 * r + 1))


SIG = (0.5, 1, 2, 4, 8, 16, 32)


def bands(a: np.ndarray) -> list[float]:
    L = np.maximum(lum(a), 1 / 4096)
    ok = (a.max(-1) < 250) & (a.max(-1) > 5)
    g = np.log2(L)
    gs = [gauss(g, s) for s in SIG]
    out = []
    for i in range(len(SIG) - 1):
        d = gs[i] - gs[i + 1]
        w = ok[...]
        out.append(float(np.sqrt(np.mean(d[w] ** 2))) if w.sum() > 100 else float("nan"))
    return out


def components(mask: np.ndarray) -> list[int]:
    """Sizes of 4-connected components (small images: simple flood fill on the masked pixels)."""
    h, w = mask.shape
    seen = np.zeros_like(mask, bool)
    sizes = []
    ys, xs = np.nonzero(mask)
    for y0, x0 in zip(ys, xs):
        if seen[y0, x0]:
            continue
        st = [(y0, x0)]
        seen[y0, x0] = True
        n = 0
        while st:
            y, x = st.pop()
            n += 1
            for yy, xx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= yy < h and 0 <= xx < w and mask[yy, xx] and not seen[yy, xx]:
                    seen[yy, xx] = True
                    st.append((yy, xx))
        sizes.append(n)
    return sizes


def chroma_logs(a: np.ndarray):
    f = a.astype(np.float32) + 1.0
    return np.log(f[..., 0] / f[..., 1]), np.log(f[..., 2] / f[..., 1])


def block_view(x: np.ndarray, bs: int) -> np.ndarray:
    h, w = (x.shape[0] // bs) * bs, (x.shape[1] // bs) * bs
    return x[:h, :w].reshape(h // bs, bs, w // bs, bs).swapaxes(1, 2)


def shadow_edges(a: np.ndarray) -> tuple[float, float]:
    """Luminance edges on one material: L ratio >= 1.5 across 4 px, chroma ratio unchanged (< 0.04 in log)."""
    L = np.maximum(gauss(lum(a), 0.7), 1 / 4096)
    rg, bg = chroma_logs(a)
    rg, bg = gauss(rg, 1.0), gauss(bg, 1.0)
    ok = (a.max(-1) < 245) & (a.max(-1) > 8)
    h, w = L.shape
    cnt, widths = 0, []
    lg = np.log2(L)
    for axis in (0, 1):
        d = 4
        if axis == 0:
            A, B = lg[:-d, :], lg[d:, :]
            cA, cB, dA, dB = rg[:-d, :], rg[d:, :], bg[:-d, :], bg[d:, :]
            oA, oB = ok[:-d, :], ok[d:, :]
        else:
            A, B = lg[:, :-d], lg[:, d:]
            cA, cB, dA, dB = rg[:, :-d], rg[:, d:], bg[:, :-d], bg[:, d:]
            oA, oB = ok[:, :-d], ok[:, d:]
        m = (np.abs(A - B) >= np.log2(1.5)) & (np.abs(cA - cB) < 0.04) & (np.abs(dA - dB) < 0.04) & oA & oB
        # one count per edge crossing: keep local maxima of |A-B| along the axis
        g = np.abs(A - B)
        if axis == 0:
            mx = np.zeros_like(m)
            mx[1:-1] = (g[1:-1] >= g[:-2]) & (g[1:-1] >= g[2:])
        else:
            mx = np.zeros_like(m)
            mx[:, 1:-1] = (g[:, 1:-1] >= g[:, :-2]) & (g[:, 1:-1] >= g[:, 2:])
        sel = m & mx
        cnt += int(sel.sum())
        ys, xs = np.nonzero(sel)
        for y, x in list(zip(ys, xs))[::7][:200]:
            # 10-90 % width along the axis on linear L, 12 px window centred on the crossing
            if axis == 0:
                c = y + d // 2
                if c - 8 < 0 or c + 8 >= h:
                    continue
                prof = L[c - 8:c + 9, x]
            else:
                c = x + d // 2
                if c - 8 < 0 or c + 8 >= w:
                    continue
                prof = L[y, c - 8:c + 9]
            lo, hi = prof.min(), prof.max()
            if hi - lo <= 0:
                continue
            p = (prof - lo) / (hi - lo)
            if p[0] > p[-1]:
                p = p[::-1]
            i10 = np.argmax(p >= 0.1)
            i90 = np.argmax(p >= 0.9)
            if i90 > i10:
                widths.append(float(i90 - i10))
    return cnt / (h * w) * 1e4, float(np.median(widths)) if widths else float("nan")


def frame_stats(a: np.ndarray) -> dict:
    Y = luma(a)
    L = np.maximum(lum(a), 1 / 4096)
    n = Y.size
    med = float(np.median(L))
    out = {
        "Y5": float(np.percentile(Y, 5)), "Y50": float(np.percentile(Y, 50)), "Y95": float(np.percentile(Y, 95)),
        "L50": med, "Lmean": float(L.mean()),
        "DR": float(np.log2(np.percentile(L, 99) / np.percentile(L, 1))),
        "deep": float((L < med / 8).mean()),
        "clip": float((a.max(-1) >= 250).mean()), "crush": float((a.max(-1) <= 5).mean()),
        "shoulder": float((a.max(-1) >= 250).sum() / max(1, ((a.max(-1) >= 225) & (a.max(-1) < 250)).sum())),
    }
    sizes = [s for s in components(Y >= 245) if 2 <= s <= 0.005 * n]
    out["glints"] = float(len(sizes))
    out["glint_px"] = float(np.median(sizes)) if sizes else float("nan")
    for i, b in enumerate(bands(a)):
        out[f"b{i + 1}"] = b
    rg, bg = chroma_logs(a)
    # flat blocks: lowest third of luma gradient
    gy, gx = np.gradient(Y)
    gm = block_view(np.hypot(gx, gy), 8).mean(axis=(2, 3))
    ok8 = block_view((a.max(-1) < 245) & (a.max(-1) > 8), 8).all(axis=(2, 3))
    sd = np.sqrt(block_view(rg, 8).std(axis=(2, 3)) ** 2 + block_view(bg, 8).std(axis=(2, 3)) ** 2)
    sel = ok8 & (gm <= np.percentile(gm[ok8], 33)) if ok8.sum() > 10 else ok8
    out["chroma_in"] = float(np.median(sd[sel])) if sel.sum() else float("nan")
    # light colour mix over near-neutral 32 px blocks
    mx, mn = a.max(-1).astype(np.float32), a.min(-1).astype(np.float32)
    satp = (mx - mn) / np.maximum(mx, 1)
    s32 = block_view(satp, 32).mean(axis=(2, 3))
    o32 = block_view((a.max(-1) < 245) & (a.max(-1) > 15), 32).mean(axis=(2, 3)) > 0.8
    r32, b32 = block_view(rg, 32).mean(axis=(2, 3)), block_view(bg, 32).mean(axis=(2, 3))
    s = o32 & (s32 < 0.25)
    out["mix"] = float(np.sqrt(r32[s].std() ** 2 + b32[s].std() ** 2)) if s.sum() >= 4 else float("nan")
    out["shadow_edges"], out["shadow_w"] = shadow_edges(a)
    return out


def summarise(rows: list[dict]) -> dict:
    keys = rows[0].keys()
    res = {}
    for k in keys:
        v = np.array([r[k] for r in rows], float)
        v = v[np.isfinite(v)]
        res[k] = [float(np.median(v)), float(np.percentile(v, 10)), float(np.percentile(v, 90))] if v.size else [None] * 3
    res["n"] = len(rows)
    return res


def video_frames(path: str, start: float, n: int, step: int) -> list[np.ndarray]:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-i", path, "-vf", f"select=not(mod(n\\,{step}))",
                          "-vsync", "0", "-frames:v", str(n), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, timeout=900).stdout
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                            "-of", "csv=p=0", path], capture_output=True, text=True, timeout=60).stdout.split(",")
    w, h = int(probe[0]), int(probe[1])
    return list(np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3))


def exposure_trace(path: str, start: float, seconds: float) -> dict:
    fr = video_frames(path, start, int(seconds * 30), 1)
    meds, means, scene = [], [], []
    prev = None
    for a in fr:
        L = lum(a)
        meds.append(float(np.median(L)))
        means.append(float(L.mean()))
        t = np.asarray(Image.fromarray(a).resize((64, 48), Image.BILINEAR)).astype(np.float32).mean(-1)
        if prev is not None:
            scene.append(float(np.abs(t - prev).mean()))
        prev = t
    m = np.array(means)
    dl = np.abs(np.diff(np.log2(m)))
    sc = np.array(scene)
    quiet = sc < np.percentile(sc, 25)
    return {"frames": len(fr), "Lmean_range": [float(m.min()), float(m.max())],
            "dlog2_per_frame_median": float(np.median(dl)), "dlog2_per_frame_p95": float(np.percentile(dl, 95)),
            "dlog2_quiet_frames_p95": float(np.percentile(dl[quiet], 95)) if quiet.sum() else None,
            "scene_change_median": float(np.median(sc)),
            "corr_gain_vs_scene": float(np.corrcoef(dl, sc)[0, 1]) if len(sc) > 3 else None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--video")
    ap.add_argument("--start", type=float, default=0)
    ap.add_argument("--frames", type=int, default=40)
    ap.add_argument("--step", type=int, default=30)
    ap.add_argument("--glob")
    ap.add_argument("--chain", action="store_true")
    ap.add_argument("--av1", action="store_true", help="put our frames through the recordings' AV1 encode first")
    ap.add_argument("--exposure-trace")
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    if a.exposure_trace:
        r = exposure_trace(a.exposure_trace, a.start, a.seconds)
        print(json.dumps({"name": a.name, **r}))
        return 0
    if a.video:
        fr = video_frames(a.video, a.start, a.frames, a.step)
    else:
        fr = [np.asarray(Image.open(p).convert("RGB")) for p in sorted(glob.glob(a.glob, recursive=True))]
    if a.av1:
        fr = [av1(f) for f in fr]
    if a.chain:
        fr = [log_chain(f) for f in fr]
    rows = [frame_stats(f) for f in fr]
    s = summarise(rows)
    s["name"] = a.name
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(s, fh)
    print(json.dumps(s))
    return 0


if __name__ == "__main__":
    sys.exit(main())
