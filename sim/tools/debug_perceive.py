"""debug: the routine's top-camera perception on the MuJoCo episode scene (seed argv[1])."""
import json, sys, logging, numpy as np, yaml
from pathlib import Path
logging.basicConfig(level=logging.WARNING)
from scipy import ndimage
from sim.mujoco import serve, episode as EP
from learning.data import randomize as RZ
import learning.eval.tasks as T
import openyam_bench as yam
seed = int(sys.argv[1]); out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
params = RZ.sample("T1", seed, 1)
stage = EP.episode_stage(params, None, None, out)
port = serve.free_port(); srv, th = serve.start_in_thread(port, params=params)
b = yam.connect(f"ws://127.0.0.1:{port}", timeout=60); b.sim.pause()
task = T.get("P4a"); cfg = yaml.safe_load(open(T.REPO / task.config))
st = task.scripted_task(b, cfg, stage, seed=seed)
b.sim.reset(seed, home=False)
print("setup", RZ.apply(b, st, params))
from lab_autonomy.executor import Executor
st.ex = Executor(b)
st.ex.settle(0.5)
import lab_autonomy.perception as P
sc = st.observe_top()
print("balls", [np.round(x.center, 4).tolist() for x in sc.balls]); print("spots", sc.spots[:3]); print("floors", sc.floor_z, {k: v.z_at for k, v in sc.planes.items()})
hm = sc.hmaps["place"]; z = hm.z; fz = sc.floor_z.get("place")
obs = np.isfinite(z); floor = obs & (np.abs(np.where(obs, z, 0) - fz) < 0.0025); high = obs & (np.where(obs, z, -np.inf) > fz + 0.0025)
walls = ndimage.binary_closing(high, structure=np.ones((3, 3)), iterations=2)
enc = ndimage.binary_fill_holes(walls) & ~walls
dist = ndimage.distance_transform_edt(~high) * hm.res
print("hm", z.shape, "obs", obs.sum(), "floor", floor.sum(), "high", high.sum(), "enclosed", enc.sum(), "floor&enc", (floor & enc).sum(), "ok", (floor & enc & (dist >= 0.0155)).sum())
np.save(out / "hm_place.npy", z)
# ascii map
for i in range(0, z.shape[0], 3):
    print("".join("#" if high[i, j] else ("." if floor[i, j] else ("o" if obs[i, j] else " ")) for j in range(0, z.shape[1], 2)))
gt = b.world["densetone"].pose.position; print("gt ball", np.round(gt, 4))
ms = b._l.run(b.aio._t.request("machine.list")); boat = [m for m in ms if m["id"] == "alumina_boat_crucible"][0]
print("boat aff_ball_00", np.round(np.array(boat["affordances"]["body/aff_ball_00"]["T_world"])[:3, 3], 4))
b.close(); srv.stop()
