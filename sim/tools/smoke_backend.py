import time, sys, numpy as np, logging
logging.basicConfig(level=logging.INFO)
from sim.mujoco import serve
import openyam_bench as yam
port = serve.free_port()
srv, th = serve.start_in_thread(port)
b = yam.connect(f"ws://127.0.0.1:{port}", timeout=60)
b.sim.pause()
st = b.state
print("desc home", b.description.arms["left"].home, b.description.arms["left"].home_gripper)
print("q0", np.round(st.left.q, 4), st.left.gripper.position, "tau", np.round(st.left.tau, 2))
print("stage_from_world", np.round(b.description.stage_from_world, 4))
t0 = time.time(); b.sim.step(240); dt = time.time() - t0
st = b.state
print("after 1s sim: q", np.round(st.left.q, 4), "tau", np.round(st.left.tau, 2), "grip", round(st.left.gripper.position, 5), f"wall {dt:.2f}s per sim s")
print("tcp left", np.round(st.left.tcp.position, 4))
for n in b.cameras.names:
    t0 = time.time(); f = b.cameras[n].read(depth=True); dt = time.time() - t0
    d = f.depth; ok = np.isfinite(d)
    print(n, f.rgb.shape, d.shape, "finite", ok.mean().round(3), "min/med/max", np.round([d[ok].min(), np.median(d[ok]), d[ok].max()], 3), f"{dt*1e3:.0f} ms")
try:
    b.cameras["top"].read(depth=False); print("RGB READ OK ?!")
except Exception as e:
    print("rgb refused:", type(e).__name__, str(e)[:100])
print([ (p.name, np.round(p.pose.position, 4).tolist()) for p in b.world.list()])
ms = b._l.run(b.aio._t.request("machine.list"))
print([(m["id"], list(m["affordances"])[:3]) for m in ms])
print(b._l.run(b.aio._t.request("mujoco.info"))["stats"])
# move test
q = np.array(b.description.arms["left"].home); q2 = q.copy(); q2[0] += 0.3
t0=time.time(); b.left.move_joints(q2, duration=1.0, wait=False); b.sim.step(300); print("move wall", round(time.time()-t0,2))
st = b.state; print("q after move", np.round(st.left.q, 4), "target", np.round(q2,4), "tau", np.round(st.left.tau,2))
b.close()
