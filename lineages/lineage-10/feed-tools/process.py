"""era2-feed: raw 640 px probe frames (camera model off, crystal JPEG q88) -> each feed (usb-v1 = veil/camera.py,
imx678 = veil/camera3.py) -> the crystal logging chain (PIL bicubic to a 256 px long side, JPEG q88), the frames the
canary reads. Same raw instant for both feeds; the camera key is the cell's (scenario|seed), the frame index the
frame's log number. Run from the era2-feed worktree root.

    python3 process.py            # every complete raw set under scratch/era2-feed/raw -> scratch/era2-feed/probes/<feed>/
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, ".")
from veil import camera as V1  # noqa: E402
from veil import camera3 as V3  # noqa: E402
from veil import canary as C  # noqa: E402

RAW = Path("/data/jane-hegemon/scratch/era2-feed/raw")
OUT = Path("/data/jane-hegemon/scratch/era2-feed/probes")
FEEDS = {"v1": V1.apply, "imx": V3.apply}
CTL_MANIFEST = Path("/data/jane-hegemon/sealed/ft-validate/P4a-control-dressed/20261118T1558Z/MANIFEST.json")


def chain(a: np.ndarray) -> Image.Image:
    im = Image.fromarray(a[..., :3].astype(np.uint8))
    s = 256.0 / max(im.size)
    if s < 1:
        im = im.resize((max(1, int(im.size[0] * s)), max(1, int(im.size[1] * s))), Image.BICUBIC)
    return im


def cam_of(name: str) -> str:
    return name.rsplit("_m1_", 1)[-1][:-4] if "_m1_" in name else name.split("_", 2)[-1][:-4]


def do(frames: list[Path], key: str, dest: dict) -> None:
    for f in frames:
        raw = np.asarray(Image.open(f).convert("RGB"))
        idx = int(f.name.split("_")[0])
        for feed, fn in FEEDS.items():
            d = dest[feed]
            d.mkdir(parents=True, exist_ok=True)
            chain(fn(raw, cam_of(f.name), key, idx)).save(d / f.name, quality=88)


def main() -> int:
    n = 0
    for pj in sorted(RAW.glob("*/probes.json")):
        d = json.loads(pj.read_text())
        for tid, probes in d["probes"].items():
            for name, seed, fdir in probes:
                if not fdir:
                    print("missing", tid, name, flush=True)
                    continue
                frames = C.pick_frames(Path(fdir))
                sc = json.loads((Path(fdir).parent / "result.json").read_text()).get("jh", {}).get("scenario") \
                    if (Path(fdir).parent / "result.json").exists() else f"{tid}/{name}"
                do(frames, f"{sc}|{seed}", {f: OUT / f / tid / name for f in FEEDS})
                n += 1
    man = json.loads(CTL_MANIFEST.read_text())["frames"]["dressed"]
    for scen, info in man.items():
        hits = sorted(h for c in ("CTL", "CTL2") for h in (RAW / c / "out").rglob(f"s{info['seed']}/crystal_frames")
                      if (h.parent / "result.json").exists())
        if not hits:
            print("control missing", scen, flush=True)
            continue
        names = list(info["frames"].keys())
        frames = [hits[0] / x for x in names if (hits[0] / x).exists()]
        if len(frames) < 3:
            frames = C.pick_frames(hits[0])
            print("control", scen, "fixed-set names not logged; middle triple", [f.name for f in frames], flush=True)
        do(frames, f"P4a/{scen}|{info['seed']}", {f: OUT / f / "CTL" / scen for f in FEEDS})
        n += 1
    print("processed", n, "probe sets", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
