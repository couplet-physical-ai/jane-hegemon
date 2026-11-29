"""The lab's own server with the kit's delivered-load read-back (tasks/kit/delivered.py) in it: the hook for a probe that
runs the lab server (tasks/kit/probe.py --delivered BODY[,BODY]; any rig started through learning.eval.batch.Server).

The lab tree (cd693aa) has no per-step plugin slot, so this entry wraps the lab's server script unchanged: it imports
robots/tools/serve_lab.py first and adds to its LabIsaacBackend, before the script runs as __main__:
- before play (_prepare_arms): the named bodies' contact report (delivered.IsaacDelivered.prepare: PhysxContactReportAPI
  threshold 0; reporting only, physics unchanged); a NAME is the prop's rigid body (delivered.resolve);
- after EVERY PhysX step (_after_step), FIRST: the step's full contact report, read once and given to the recorder and,
  on a tick's last step, to the wrist F/T's ContactCapture exactly as its own capture() would take it (lab cd693aa
  robots/lab_autonomy/wrist_sense.py: omni.physx fills the friction anchors only for a step's first full read, so both
  readers get the anchors); then the lab's own _after_step (contact trace, deep-contact audit) unchanged;
- the server op ``kit.delivered``: action "phase" (name, stated) starts a phase, action "block" answers the recorder's
  block (delivered.Recorder.block: the rows' ``delivered`` block).
Measurement only: no command, no limit, no write to the sim. Off (no KIT_DELIVERED_BODIES): never imported.

    with through(B, ["part"]):            # learning.eval.batch as B: the server is started through this entry
        srv.start(stage, env)
    query(bench, action="phase", name="press", stated={"part": {"force": [0, 0, -20]}})
    ...
    row["delivered"] = query(bench, action="block")
"""
from __future__ import annotations

import contextlib
import logging
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
ENV_SCRIPT = "KIT_DELIVERED_SCRIPT"
ENV_BODIES = "KIT_DELIVERED_BODIES"
ENV_HAND = "KIT_DELIVERED_HAND"
ENV_FRONTEND = "KIT_DELIVERED_FRONTEND"
ENV_SETTLE = "KIT_DELIVERED_SETTLE_S"
OP = "kit.delivered"
log = logging.getLogger("kit.delivered")


def _split(s: str | None) -> list[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


# ------------------------------------------------------------------------------------------------- client side
@contextlib.contextmanager
def through(batch_module, bodies, hand=(), frontend: str = "numpy", settle_s: float | None = None):
    """Start the lab server through this entry while the block runs: learning.eval.batch.Server.start's Popen of the
    server script (argv [..., <script>, "serve", "--backend", ...]) runs this file instead, with the script and the
    bodies in its environment. Any other Popen passes through untouched; restored on exit."""
    sp = batch_module.subprocess
    orig = sp.Popen

    def popen(args, *a, **kw):
        if isinstance(args, (list, tuple)) and "serve" in args and "--backend" in args:
            args = list(args)
            i = args.index("serve") - 1
            env = dict(kw.get("env") or os.environ)
            env.update({ENV_SCRIPT: str(args[i]), ENV_BODIES: ",".join(bodies), ENV_HAND: ",".join(hand),
                        ENV_FRONTEND: frontend})
            if settle_s is not None:
                env[ENV_SETTLE] = str(float(settle_s))
            args[i] = str(HERE)
            kw["env"] = env
        return orig(args, *a, **kw)

    sp.Popen = popen
    try:
        yield
    finally:
        sp.Popen = orig


def query(bench, **kw) -> dict:
    """One ``kit.delivered`` call through an openyam_bench client (the lab's world.contacts / wrist.read pattern)."""
    return bench._l.run(bench.aio._t.request(OP, **kw))


# ------------------------------------------------------------------------------------------------- server side
def _delivered():
    """tasks/kit/delivered.py loaded by file as the module ``kit_delivered`` (stdlib-only at import): in the server the
    lab's learning/eval/tasks.py is the top-level ``tasks``, so the kit package is never put on its path."""
    import importlib.util   # noqa: PLC0415

    m = sys.modules.get("kit_delivered")
    if m is None:
        spec = importlib.util.spec_from_file_location("kit_delivered", HERE.parent / "delivered.py")
        m = importlib.util.module_from_spec(spec)
        sys.modules["kit_delivered"] = m
        spec.loader.exec_module(m)
    return m


def install(serve_lab, bodies: list[str], hand: list[str], frontend: str = "numpy", settle_s: float | None = None) -> None:
    """Add the recorder to serve_lab.LabIsaacBackend (module doc). Read-only additions."""
    D = _delivered()

    cls = serve_lab.LabIsaacBackend
    orig_prepare, orig_after = cls._prepare_arms, cls._after_step

    def _prepare_arms(self, *a, **kw):
        self._kit_delivered = None
        try:
            paths = D.resolve(self.stage, bodies)
            dl = D.IsaacDelivered(self.stage, paths, hand=hand, frontend=frontend,
                                  settle_s=D.SETTLE_S if settle_s is None else settle_s)
            dl.info["names"] = list(bodies)
            dl.prepare()
            self._kit_delivered = dl
            log.info("kit delivered read-back on: %s", dl.info)
        except Exception as e:  # noqa: BLE001 - the op answers the error; the server runs as without it
            self._kit_delivered_error = repr(e)
            log.exception("kit delivered read-back not installed")
        out = orig_prepare(self, *a, **kw)
        dl = getattr(self, "_kit_delivered", None)
        if dl is not None and getattr(self, "physics_dt", None):   # the step the server runs (its scene revert, its tick)
            dl.set_rate(self.physics_dt)
        return out

    def _after_step(self) -> None:
        dl = getattr(self, "_kit_delivered", None)
        if dl is None:
            return orig_after(self)
        from omni.physx import get_physx_simulation_interface   # noqa: PLC0415

        rep = get_physx_simulation_interface().get_full_contact_report()   # the step's FIRST full read
        try:
            dl.step(report=rep)
        except Exception:  # noqa: BLE001 - counted; a reading never stops the server
            dl.errors += 1
            if dl.errors <= 5:
                log.exception("kit delivered step failed")
        cap = getattr(self, "_wrist_capture", None)
        if cap is None or not getattr(self, "_last_step", True):
            return orig_after(self)
        try:   # the wrist F/T's capture of this step from the same first read (its own capture() reproduced)
            from lab_autonomy import wrist_sense as WS   # noqa: PLC0415

            h = float(getattr(self, "physics_dt", None) or self.dt)
            cap.csum = WS.contact_sums(rep[0], rep[1], rep[2], cap.owner, h)
            cap.miss += cap.csum["_miss"]
            cap.tick = getattr(self, "_tick_seq", None)
            cap.n += 1
        except Exception:  # noqa: BLE001
            cap.errors += 1
        self._wrist_capture = None
        try:
            orig_after(self)
        finally:
            self._wrist_capture = cap

    cls._prepare_arms = _prepare_arms
    cls._after_step = _after_step


class DeliveredPlugin:
    """openyam_bench server plugin: the ``kit.delivered`` op."""

    def __init__(self):
        self.server = None

    def start(self, server) -> None:
        self.server = server
        server.extra_ops[OP] = self._op

    def on_tick(self, server, state, commands) -> None:
        pass

    def close(self) -> None:
        pass

    async def _op(self, net, conn, action: str = "block", name: str | None = None, stated: dict | None = None, **_):
        def go():
            be = getattr(self.server, "backend", None)
            dl = getattr(be, "_kit_delivered", None)
            if dl is None:
                return {"on": False, "error": getattr(be, "_kit_delivered_error", None)}
            if action == "phase":
                st = stated
                if st:   # the probe's names -> the resolved prim paths
                    m = dict(zip(dl.info.get("names") or dl.bodies, dl.bodies))
                    st = {m.get(k, k): v for k, v in st.items()}
                dl.phase(name or "phase", st)
                return {"on": True, "phase": name, "step": dl.rec.k}
            return {"on": True, **dl.block({"errors": dl.errors})}

        return await net._call(go)


def install_plugin() -> None:
    import openyam_bench.server.core as core   # noqa: PLC0415

    orig = core.BenchServer.__init__

    def init(self, *a, **kw):
        orig(self, *a, **kw)
        self.plugins.append(DeliveredPlugin())

    core.BenchServer.__init__ = init


def main() -> None:
    import runpy   # noqa: PLC0415

    if sys.path and Path(sys.path[0] or ".").resolve() == HERE.parent:
        sys.path.pop(0)   # never shadow top-level modules with tasks/kit's own (stage.py, build.py, ...)
    script = Path(os.environ[ENV_SCRIPT]).resolve()
    lab = next(p for p in script.parents if (p / "robots" / "tools" / "serve_lab.py").exists())
    sys.path.insert(0, str(script.parent))          # as `python <script>` has it (the kit is loaded by file)
    sys.path.insert(0, str(lab / "robots" / "tools"))
    import serve_lab   # noqa: PLC0415  (the lab's server module, the one the script imports)

    settle = os.environ.get(ENV_SETTLE)
    install(serve_lab, _split(os.environ.get(ENV_BODIES)), _split(os.environ.get(ENV_HAND)),
            os.environ.get(ENV_FRONTEND) or "numpy", float(settle) if settle else None)
    install_plugin()
    sys.argv[0] = str(script)
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main()
