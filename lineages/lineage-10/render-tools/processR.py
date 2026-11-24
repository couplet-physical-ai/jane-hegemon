"""era2-render: raw 640 px frames (camera model off) -> canary frames per arm, same raw instant for every arm.

Arms (frames only; the harness is the canary script's business):
  v1  : usb-v1 (veil/camera.py)                       -> 256 px log chain   (arm A's control: old feed)
  imx : imx678-v1 (veil/camera3.py)                   -> 256 px log chain   (arm B: level 7 + new feed)
  lin : level 8's linear response, then imx678-v1     -> 256 px log chain   (arm C: B + level 8)

`lin` = the raw frame (rendered through lab-world's ACES operator, op 6) mapped per pixel through the measured inverse of
Kit's op-6 curve back to exposed scene-linear light, clipped at 1 and sRGB-encoded: exactly what the renderer writes with
op 1 (level 8), except for 8-bit quantisation in the highlights (LUT from a lane render's HdrColor AOV and its op-6
frame, validated against a real op-1 render of the same scene: mean |d| 0.54 DN, p99 3 DN; aces_to_linear_lut.json).

    python3 processR.py <raw dir with probes.json | rawcontrol dir> <out root> [--ctl]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, ".")
from veil import camera as V1  # noqa: E402
from veil import camera3 as V3  # noqa: E402
from veil import canary as C  # noqa: E402

LUT = np.asarray(json.loads(Path("/data/jane-hegemon/scratch/era2-render/aces_to_linear_lut.json").read_text())["lut"],
                 np.uint8)
CTL_MANIFEST = Path("/data/jane-hegemon/sealed/ft-validate/P4a-control-dressed/20261118T1558Z/MANIFEST.json")


def lin(a: np.ndarray) -> np.ndarray:
    return LUT[a[..., :3].astype(np.uint8)]


FEEDS = {"v1": lambda a, c, k, i: V1.apply(a, c, k, i), "imx": lambda a, c, k, i: V3.apply(a, c, k, i),
         "lin": lambda a, c, k, i: V3.apply(lin(a), c, k, i)}


def chain(a: np.ndarray) -> Image.Image:
    im = Image.fromarray(a[..., :3].astype(np.uint8))
    s = 256.0 / max(im.size)
    if s < 1:
        im = im.resize((max(1, int(im.size[0] * s)), max(1, int(im.size[1] * s))), Image.BICUBIC)
    return im


def cam_of(name: str) -> str:
    return name.rsplit("_m1_", 1)[-1][:-4] if "_m1_" in name else name.split("_", 2)[-1][:-4]


def do(frames: list[Path], key: str, dest: dict, raw_dest: Path | None = None) -> None:
    for f in frames:
        raw = np.asarray(Image.open(f).convert("RGB"))
        idx = int(f.name.split("_")[0])
        if raw_dest is not None:
            raw_dest.mkdir(parents=True, exist_ok=True)
            Image.fromarray(raw).save(raw_dest / (f.stem + ".png"))
        for feed, fn in FEEDS.items():
            d = dest[feed]
            d.mkdir(parents=True, exist_ok=True)
            chain(fn(raw, cam_of(f.name), key, idx)).save(d / f.name, quality=88)


def main() -> int:
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    n = 0
    if "--ctl" in sys.argv:   # era2-feed process.py's control mapping: MANIFEST scenario -> seed -> the fixed triple
        man = json.loads(CTL_MANIFEST.read_text())["frames"]["dressed"]
        for scen, info in man.items():
            hits = sorted(h for h in (src / "out").rglob(f"s{info['seed']}/crystal_frames")
                          if (h.parent / "result.json").exists())
            if not hits:
                print("control missing", scen, flush=True)
                continue
            names = list(info["frames"].keys())
            frames = [hits[0] / x for x in names if (hits[0] / x).exists()]
            if len(frames) < 3:
                frames = C.pick_frames(hits[0])
                print("control", scen, "fixed-set names not logged; middle triple", [f.name for f in frames], flush=True)
            do(frames, f"P4a/{scen}|{info['seed']}", {f: out / f / "CTL" / scen for f in FEEDS}, out / "raw" / "CTL" / scen)
            n += 1
        print("control probes", n)
        return 0
    d = json.loads((src / "probes.json").read_text())
    for tid, probes in d["probes"].items():
        for name, seed, fdir in probes:
            if not fdir:
                print("missing", tid, name, flush=True)
                continue
            frames = C.pick_frames(Path(fdir))
            do(frames, f"{tid}|{name}|{seed}", {f: out / f / tid / name for f in FEEDS}, out / "raw" / tid / name)
            n += 1
    print("task probes", n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
