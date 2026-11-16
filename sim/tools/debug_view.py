"""debug-only (JH_MUJOCO_DEBUG_RGB=1): top camera RGB + depth PNGs of the MuJoCo episode scene for a human."""
import os, sys, numpy as np
from pathlib import Path
os.environ["JH_MUJOCO_DEBUG_RGB"] = "1"
from PIL import Image
from sim.mujoco import serve
from learning.data import randomize as RZ
import openyam_bench as yam
seed = int(sys.argv[1]); out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
params = RZ.sample("T1", seed, 1)
port = serve.free_port(); srv, th = serve.start_in_thread(port, params=params)
b = yam.connect(f"ws://127.0.0.1:{port}", timeout=60); b.sim.pause()
for cam in ("top",):
    f = b.cameras[cam].read(depth=False); Image.fromarray(f.rgb).save(out / f"{cam}_rgb.png")
    d = b.cameras[cam].read(depth=True).depth; d = np.where(np.isfinite(d), d, 0)
    Image.fromarray((255 * np.clip((d - 0.4) / 0.6, 0, 1)).astype(np.uint8)).save(out / f"{cam}_depth.png")
b.close(); srv.stop()
