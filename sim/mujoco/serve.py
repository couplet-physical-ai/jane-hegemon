"""The MuJoCo bench server: openyam_bench's BenchServer (the same control loop, controllers and openyam-bench/1 wire
protocol the lab's Isaac servers run) on :class:`~sim.mujoco.backend.MuJoCoBackend`, plus the server ops the P4a
episode, its referee and the physics chaos classes call on the Isaac servers' plugins:

    machine.list            lab_autonomy.machines (the boat's and dish's live affordance frames, bench world)
    praxrec.prop_velocity   learning.data.praxrec (chaos: a bump = a free body's velocity, bench world frame)
    praxrec.usd_set         Unsupported (lights: rendering only -> Isaac)
    praxrec.camera_fx       Unsupported (RGB effects -> Isaac)
    eval.read_cams          Unsupported (RGB views -> Isaac)
    mujoco.info             the backend's identity (scene sha256, contact model, step / render counters)
    wrist.read              lab_autonomy.wrist_sense (wrist force/torque from cfrc_int; lab trees that have it)
    chaos.stall_hold/release  learning.chaos.v2.ops_temporal.StallOps (the arm controllers' trajectory clock; unchanged)

    python -m sim.mujoco.serve --port 8790 [--params params.json] [--overrides ov.json]   (debugging; episode.py runs
                                                                                           it in-process per episode)
"""
from __future__ import annotations

import argparse
import json
import logging
import socket
from pathlib import Path

from openyam_bench.server.backend import Unsupported

log = logging.getLogger("jh.sim.mujoco.serve")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def install_ops(server) -> None:
    be = server.backend
    from openyam_bench.server.net import OpError

    async def machine_list(net, conn, **_):
        return await net._call(be.machines)

    async def prop_velocity(net, conn, prop: str = "", path: str = "", linear=None, angular=None, **_):
        from .backend import PROPS, USD_BODY

        body = USD_BODY.get(path) if path else PROPS.get(prop) or be._spawned_names.get(prop)
        if body is None:
            raise OpError("not_found", f"mujoco: no free body for prop={prop!r} path={path!r}")
        return await net._call(lambda: {"prop": prop or path, **be.set_body_velocity(body, linear, angular)})

    def unsupported(what: str):
        async def op(net, conn, **_):
            raise OpError("unsupported", f"mujoco: {what} is Isaac-only (needs:[rgb])")
        return op

    async def info(net, conn, **_):
        return await net._call(be.info)

    server.extra_ops.update({
        "machine.list": machine_list,
        "praxrec.prop_velocity": prop_velocity,
        "praxrec.usd_set": unsupported("praxrec.usd_set (lights)"),
        "praxrec.camera_fx": unsupported("praxrec.camera_fx (RGB camera effects)"),
        "eval.read_cams": unsupported("eval.read_cams (RGB views)"),
        "mujoco.info": info,
    })


def make_server(port: int, params: dict | None = None, overrides: dict | None = None, scene_xml=None, contact=None,
                host: str = "127.0.0.1", actuators: str = "ideal"):
    from openyam_bench.description import default_description
    from openyam_bench.server.core import BenchServer

    from .backend import MuJoCoBackend

    desc = default_description("mujoco")
    be = MuJoCoBackend(desc, scene_xml=scene_xml, params=params, overrides=overrides, contact=contact, actuators=actuators)
    plugins = []
    try:  # chaos v2 control stalls (chaos.stall_hold / stall_release): backend-agnostic, they act on the BenchServer's
        # arm controllers (the trajectory clock), not on the sim; passive unless a temporal scenario calls them
        from learning.chaos.v2.ops_temporal import StallOps

        plugins.append(StallOps())
    except Exception as e:  # noqa: BLE001 - no lab tree on PYTHONPATH (unit tests): no stall ops
        log.info("no chaos v2 stall ops: %r", e)
    try:  # wrist force/torque reading (op wrist.read; Era 2): measurement only, passive until the first read. A lab
        # tree older than the module (lab_commit before it) has no wrist_sense: no op, nothing else changes
        from lab_autonomy.wrist_sense import WristSensePlugin

        plugins.append(WristSensePlugin())
    except ImportError as e:
        log.info("no wrist.read op: %r", e)
    srv = BenchServer(be, host=host, port=port, mode="paused", plugins=plugins)
    install_ops(srv)
    return srv


def start_in_thread(port: int, **kw):
    """BenchServer.run_in_thread: the backend (MuJoCo model, GL context) lives on the server's control thread."""
    srv = make_server(port, **kw)
    th = srv.run_in_thread(serve_network=True)
    return srv, th


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--params")
    ap.add_argument("--overrides")
    ap.add_argument("--scene")
    ap.add_argument("--actuators", default="ideal", choices=("ideal", "recorded"),
                    help="D103: recorded = the motors' recorded torque ceilings (default ideal = as before)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    params = json.loads(Path(a.params).read_text()) if a.params else None
    ov = json.loads(Path(a.overrides).read_text()) if a.overrides else None
    srv = make_server(a.port, params=params, overrides=ov, scene_xml=a.scene, host="127.0.0.1", actuators=a.actuators)
    srv.run(serve_network=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
