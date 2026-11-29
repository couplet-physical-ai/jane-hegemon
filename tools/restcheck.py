#!/usr/bin/env python3
"""restcheck: the no-robot rest check of a task package's start state (lineage-12 exam-push gate, jh-l12-restcheck).

    python tools/restcheck.py <package dir>... --lab <lab tree> --work <dir> (--detail | --aggregate) [--private-out F]
    python tools/restcheck.py --tasks-dir <tasks> --select all|exposed|others ...   (packages chosen by exam names)

The question (overseer 05:23Z Nov 29, l12-world/L12-NOTES.md "P4a station drift"): do a task's RESTING items stay put
when nothing touches them? Items on an island that stays awake creep (the lab stage's P4a station: ~1.5 mm/s while
awake, l12-world/p4arate.md). A resting item that moves > 0.5 mm with no robot is an outcome risk (a station / at-rest
/ placement metric reads it) and gates the exam push until fixed or excluded.

The stage: the REAL episode stage a lane builds for the task, by the lane's own code: tasks.kit.stage.write_stage
(the package's setting + realism layers, the lab tree's OpenYAM cell and PhysicsScene: GPU, TGS, the lab's rate and
iteration clamps (480 Hz, 64 / 64 on world-l12-final), the task's own physics_hz when task.json authors it), the kit
params a lane carries (the dressing key the task was built with, colour "linear" on a decoded layer), EVERY condition of
the task (--conditions all, the default; --conditions nominal: the nominal one, else the first listed), each at its
nominal start (tasks.kit.layout with every jitter draw at the middle of its range, as tools/overlapcheck.py's nominal;
the profile does not move a prop). One record per (package, condition). Before play, as the lane server does it: physxScene:
enableExternalForcesEveryIteration = True unless the stage authors it (openyam_bench server _external_forces_every_
iteration), and the PhysicsScene's body rule (exowatt:bodyMaxAngularVelocity, the lab's robots/lab_autonomy/body_rules
.apply). The robot is ABSENT: /World/Bench/left_arm and /World/Bench/right_arm are deactivated (session layer); the
cell's static parts (lift base, devbox, bracket) stay. Nothing else is edited: no sleep threshold, no damping, no
friction, no solver count; a contact report (threshold 0, reporting only) is applied to every tracked body.

The run: --secs (10) of physics in steps of 1 / rate (omni.physx simulate / fetch_results on the attached stage), gravity
on. Every DYNAMIC rigid body outside the cell is tracked (props, jointed parts of the setting, Era-2 rigid parts): its
PhysX pose every step, its sleep state every 0.1 s, its contacts every step (partner collider, deepest separation,
first / last step). Per body:
  settle = max |p(t) - p(0)| over 0 <= t <= --settle (1 s); creep = max |p(t) - p(settle)| over settle <= t <= end;
  the same for rotation (deg) and for the body's bounding-box corners (the largest point displacement, mm);
  asleep at the end, the asleep fraction, the first asleep time, wake-ups; its supports (partners in contact).
Pass rule (per body, every body; no task authors a prop as falling or moving at start): settle <= --tol-mm (0.5) and
creep <= --tol-mm (translation of the body origin). A condition passes when every body passes; a package passes when
every one of its conditions ran and passed.

Output modes:
- --detail (non-sealed packages only): per package and body, the numbers, supports and sleep (text; JSON lines with
  --json-out).
- --aggregate (sealed packages): COUNTS ONLY on stdout, fixed labels and integers: packages scanned / failed / pass /
  fail, bodies by kind, failing bodies by band, by kind, by support kind, awake or asleep. No task id, prim path, prop
  name, title or text; USD / Isaac output is silenced (it names prims and files); a failure prints its exception type.
- --private-out FILE: the per-body detail goes ONLY to FILE (mode 0600), stdout as --aggregate.
Measurement only: nothing is written to a package, the lab tree or a robot.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(REPO / "tools") not in sys.path:
    sys.path.insert(0, str(REPO / "tools"))

import overlapcheck as OC   # noqa: E402  (stdlib part only: layouts, kit params, owner, selection)

TOL_MM = 0.5
SECS = 10.0
SETTLE_S = 1.0
SLEEP_EVERY_S = 0.1
BANDS = ((0.5, 1.0), (1.0, 5.0), (5.0, math.inf))
KINDS = ("prop", "jointed", "setting-dynamic", "era2")
SUPPORT_KINDS = ("static", "prop", "jointed", "kinematic", "robot-cell", "none")
ARMS = ("/World/Bench/left_arm", "/World/Bench/right_arm")
_SAFE_TYPE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,40}$")


# ------------------------------------------------------------------------------------------------ stdlib helpers
def nominal_layout(task: dict, condition: str) -> dict:
    """tasks.kit.layout with every jitter draw at the middle of its range (tools/overlapcheck.py's "nominal")."""
    import tasks.kit as K   # noqa: PLC0415

    class _Mid:
        def uniform(self, a, b):
            return (float(a) + float(b)) / 2.0

    class _MidMod:
        def Random(self, *_a, **_k):   # noqa: N802 - mirrors random.Random
            return _Mid()
    orig = K.random
    K.random = _MidMod()
    try:
        return K.layout(task, condition, 0)
    finally:
        K.random = orig


def start_condition(task: dict) -> str:
    conds = list(task.get("conditions") or [])
    return "nominal" if "nominal" in conds else (conds[0] if conds else "nominal")


def band(mm: float) -> str:
    for lo, hi in BANDS:
        if lo < mm <= hi or (hi == math.inf and mm > lo):
            return f"{lo:g}-{hi:g} mm" if hi != math.inf else f"> {lo:g} mm"
    return "<= 0.5 mm"


def quat_angle_deg(q0, q1) -> float:
    d = abs(sum(a * b for a, b in zip(q0, q1)))
    return math.degrees(2.0 * math.acos(min(1.0, d)))


def body_pass(b: dict, tol_mm: float = TOL_MM) -> bool:
    return b["settle_mm"] <= tol_mm and b["creep_mm"] <= tol_mm


def support_kind(b: dict) -> str:
    """The kind of the body's main support: the partner it touched in the most steps (a static collider, a prop, a
    jointed part, a kinematic body, the robot cell's statics) or none."""
    ps = b.get("partners") or []
    if not ps:
        return "none"
    p = max(ps, key=lambda q: (q["steps"], -q["min_mm"]))
    s = p.get("side") or "static"
    return s if s in SUPPORT_KINDS else "static"


def aggregate(results: list[dict], tol_mm: float = TOL_MM) -> dict:
    """COUNTS ONLY from per-package results; nothing in the returned dict is a name, an id or a path."""
    agg = {"packages_scanned": 0, "packages_failed": 0, "packages_pass": 0, "packages_fail": 0,
           "conditions_run": 0, "conditions_failed": 0, "conditions_pass": 0, "conditions_fail": 0,
           "packages_fail_settle": 0, "packages_fail_creep": 0, "packages_with_body_awake_at_end": 0,
           "packages_not_covered_deformable_or_particle": 0, "packages_with_task_physics_hz": 0,
           "packages_with_machine_behaviour": 0, "packages_rate_not_480_64": 0,
           "bodies": 0, "bodies_by_kind": {k: 0 for k in KINDS}, "bodies_awake_at_end": 0,
           "bodies_fail": 0, "bodies_fail_settle_only": 0, "bodies_fail_creep_only": 0, "bodies_fail_both": 0,
           "fail_by_creep_band": {band(lo + 1e-6): 0 for lo, _ in BANDS},
           "fail_by_settle_band": {band(lo + 1e-6): 0 for lo, _ in BANDS},
           "fail_by_kind": {k: 0 for k in KINDS}, "fail_by_support": {k: 0 for k in SUPPORT_KINDS},
           "fail_awake_at_end": 0, "fail_asleep_at_end": 0,
           "pass_bodies_with_rotation_over_1deg": 0, "bodies_start_overlap": 0,
           "failures_by_type": {}}
    fails = Counter()
    by_pkg: dict = {}
    for i, r in enumerate(results):   # one record per (package, condition); grouped by package (never printed)
        by_pkg.setdefault(r.get("task", i), []).append(r)
    for recs in by_pkg.values():
        okr = [r for r in recs if r.get("ok")]
        if len(okr) < len(recs):
            agg["packages_failed"] += 1
        if not okr:
            for r in recs:
                agg["conditions_failed"] += 1
                et = str(r.get("error_type") or "error")
                fails[et if _SAFE_TYPE.match(et) else "other"] += 1
            continue
        agg["packages_scanned"] += 1
        pk_bodies = [b for r in okr for b in (r.get("bodies") or [])]
        if any(r.get("task_physics_hz") for r in okr):
            agg["packages_with_task_physics_hz"] += 1
        if any(r.get("machine_behaviours") for r in okr):
            agg["packages_with_machine_behaviour"] += 1
        if any((r.get("not_covered") or {}).get("deformable_or_particle") for r in okr):
            agg["packages_not_covered_deformable_or_particle"] += 1
        if any(not ((r.get("scene") or {}).get("hz") == 480 and (r.get("scene") or {}).get("min_pos_iters") == 64
                    and (r.get("scene") or {}).get("max_pos_iters") == 64) for r in okr):
            agg["packages_rate_not_480_64"] += 1
        agg["packages_fail" if any(not body_pass(b, tol_mm) for b in pk_bodies) else "packages_pass"] += 1
        if any(b["settle_mm"] > tol_mm for b in pk_bodies):
            agg["packages_fail_settle"] += 1
        if any(b["creep_mm"] > tol_mm for b in pk_bodies):
            agg["packages_fail_creep"] += 1
        if any(not b.get("asleep_end") for b in pk_bodies):
            agg["packages_with_body_awake_at_end"] += 1
        for r in recs:
            if not r.get("ok"):
                agg["conditions_failed"] += 1
                et = str(r.get("error_type") or "error")
                fails[et if _SAFE_TYPE.match(et) else "other"] += 1
                continue
            agg["conditions_run"] += 1
            agg["conditions_fail" if any(not body_pass(b, tol_mm) for b in r.get("bodies") or []) else "conditions_pass"] += 1
        for b in (b for r in okr for b in (r.get("bodies") or [])):
            agg["bodies"] += 1
            k = b.get("kind") if b.get("kind") in KINDS else "prop"
            agg["bodies_by_kind"][k] += 1
            if not b.get("asleep_end"):
                agg["bodies_awake_at_end"] += 1
            if b.get("start_overlap"):
                agg["bodies_start_overlap"] += 1
            if body_pass(b, tol_mm):
                if max(b["settle_deg"], b["creep_deg"]) > 1.0:
                    agg["pass_bodies_with_rotation_over_1deg"] += 1
                continue
            agg["bodies_fail"] += 1
            s, c = b["settle_mm"] > tol_mm, b["creep_mm"] > tol_mm
            agg["bodies_fail_both" if s and c else "bodies_fail_settle_only" if s else "bodies_fail_creep_only"] += 1
            if c:
                agg["fail_by_creep_band"][band(b["creep_mm"])] += 1
            if s:
                agg["fail_by_settle_band"][band(b["settle_mm"])] += 1
            agg["fail_by_kind"][k] += 1
            agg["fail_by_support"][support_kind(b)] += 1
            agg["fail_awake_at_end" if not b.get("asleep_end") else "fail_asleep_at_end"] += 1
    agg["failures_by_type"] = dict(sorted(fails.items()))
    return agg


def aggregate_text(agg: dict, tol_mm: float = TOL_MM, secs: float = SECS, settle_s: float = SETTLE_S) -> str:
    """The aggregate as text: fixed labels and integers only."""
    L = [f"restcheck AGGREGATE (counts only; {secs:g} s at rest, robot absent; a body passes when settle 0-{settle_s:g} s "
         f"and creep {settle_s:g}-{secs:g} s are both <= {tol_mm:g} mm)",
         f"  packages scanned: {int(agg['packages_scanned'])}",
         f"  packages with a condition not run: {int(agg['packages_failed'])}",
         f"  packages PASS (every condition run passes): {int(agg['packages_pass'])}",
         f"  packages FAIL: {int(agg['packages_fail'])} (settle {int(agg['packages_fail_settle'])}, creep "
         f"{int(agg['packages_fail_creep'])})",
         f"  conditions run: {int(agg['conditions_run'])} (PASS {int(agg['conditions_pass'])}, FAIL {int(agg['conditions_fail'])}); "
         f"not run: {int(agg['conditions_failed'])}",
         f"  packages with a body awake at the end: {int(agg['packages_with_body_awake_at_end'])}",
         f"  packages whose scene is not 480 Hz / 64-64: {int(agg['packages_rate_not_480_64'])} (task physics_hz authored: "
         f"{int(agg['packages_with_task_physics_hz'])})",
         f"  packages with a lab machine behaviour: {int(agg['packages_with_machine_behaviour'])}",
         f"  packages with deformable / particle objects (not tracked): {int(agg['packages_not_covered_deformable_or_particle'])}",
         f"  dynamic bodies (summed over conditions): {int(agg['bodies'])} (" + ", ".join(f"{k} {int(agg['bodies_by_kind'][k])}" for k in KINDS) + ")",
         f"  bodies awake at the end: {int(agg['bodies_awake_at_end'])}; bodies overlapping at start (< -0.05 mm): "
         f"{int(agg['bodies_start_overlap'])}",
         f"  bodies FAIL: {int(agg['bodies_fail'])} (settle only {int(agg['bodies_fail_settle_only'])}, creep only "
         f"{int(agg['bodies_fail_creep_only'])}, both {int(agg['bodies_fail_both'])})",
         "  failing bodies by creep band: " + ", ".join(f"{k} {int(v)}" for k, v in agg["fail_by_creep_band"].items()),
         "  failing bodies by settle band: " + ", ".join(f"{k} {int(v)}" for k, v in agg["fail_by_settle_band"].items()),
         "  failing bodies by kind: " + ", ".join(f"{k} {int(agg['fail_by_kind'][k])}" for k in KINDS),
         "  failing bodies by main support: " + ", ".join(f"{k} {int(agg['fail_by_support'][k])}" for k in SUPPORT_KINDS),
         f"  failing bodies awake at the end: {int(agg['fail_awake_at_end'])}, asleep: {int(agg['fail_asleep_at_end'])}",
         f"  passing bodies rotating > 1 deg: {int(agg['pass_bodies_with_rotation_over_1deg'])}"]
    if agg["failures_by_type"]:
        L.append("  failures by exception type: " + ", ".join(
            f"{k if _SAFE_TYPE.match(k) else 'other'} {int(v)}" for k, v in agg["failures_by_type"].items()))
    return "\n".join(L)


def detail_text(results: list[dict], tol_mm: float = TOL_MM) -> str:
    L = []
    for r in results:
        if not r.get("ok"):
            L.append(f"{r.get('task')} [{r.get('condition')}]: FAILED {r.get('error_type')}: {str(r.get('error', ''))[:300]}")
            continue
        bodies = r.get("bodies") or []
        bad = [b for b in bodies if not body_pass(b, tol_mm)]
        sc = r.get("scene") or {}
        w_c = max(bodies, key=lambda b: b["creep_mm"], default=None)
        w_s = max(bodies, key=lambda b: b["settle_mm"], default=None)
        L.append(f"{r['task']} [{r.get('condition')}]: {'FAIL' if bad else 'PASS'}  {sc.get('hz')} Hz {sc.get('min_pos_iters')}/"
                 f"{sc.get('max_pos_iters')}  bodies {len(bodies)}, failing {len(bad)}, awake at end "
                 f"{sum(not b.get('asleep_end') for b in bodies)}; worst creep "
                 + (f"{w_c['creep_mm']:.3f} mm ({w_c['name']})" if w_c else "-") + "; worst settle "
                 + (f"{w_s['settle_mm']:.3f} mm ({w_s['name']})" if w_s else "-") + f"; {r.get('seconds', 0):.0f} s")
        for b in sorted(bad, key=lambda b: -max(b["creep_mm"], b["settle_mm"])):
            sup = sorted(b.get("partners") or [], key=lambda q: -q["steps"])[:3]
            L.append(f"    {b['name']} [{b['kind']}, {b.get('mass_kg')} kg]: settle {b['settle_mm']:.3f} mm "
                     f"({b['settle_deg']:.3f} deg, dz {b['settle_dz_mm']:+.3f}), creep {b['creep_mm']:.3f} mm "
                     f"({b['creep_deg']:.3f} deg, dz {b['creep_dz_mm']:+.3f}, last 1 s {b['rate_last_mm_s']:.3f} mm/s); "
                     f"corner settle/creep {b['corner_settle_mm']:.3f}/{b['corner_creep_mm']:.3f} mm; asleep end "
                     f"{b['asleep_end']} (frac {b['asleep_frac']:.2f}, first {b['first_asleep_s']}, wakes {b['wakes']})")
            for q in sup:
                L.append(f"        on {q['other']} [{q['side']}, {q.get('type')}, dims {q.get('dims_mm')} mm]: steps "
                         f"{q['steps']}, min sep {q['min_mm']:+.3f} mm, at start {q.get('start_mm')}, |nz| {q.get('nz')}")
    return "\n".join(L)


def write_private(path: Path, results: list[dict]) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"tool": "restcheck", "results": results}, f)


def machine_behaviours(stage, lab: Path) -> int:
    """Composed roots the lab server's MachinesPlugin would step: customData exowatt.state_api with a behaviour script
    assets/equipment/<id>/behavior_<id>.py in the lab tree (none = the server runs no machine on this stage)."""
    from pxr import Usd   # noqa: PLC0415
    n = 0
    for p in Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies(Usd.PrimDefaultPredicate)):
        cd = p.GetCustomDataByKey("exowatt")
        if isinstance(cd, dict) and cd.get("state_api") and cd.get("id"):
            i = str(cd["id"])
            if (Path(lab) / "assets" / "equipment" / i / f"behavior_{i}.py").exists():
                n += 1
    return n


# ------------------------------------------------------------------------------------------------ Isaac side
class Rester:
    """One Isaac process running packages one after another (box side, the lanes' python)."""

    def __init__(self, lab: Path, work: Path, quiet: bool):
        self.lab, self.work = Path(lab), Path(work)
        from isaacsim import SimulationApp   # noqa: PLC0415
        lvl = "fatal" if quiet else "error"
        self.app = SimulationApp({"headless": True, "extra_args": [f"--/log/fileLogLevel={lvl}", f"--/log/outputStreamLevel={lvl}"]})
        import carb   # noqa: PLC0415
        import omni.physx   # noqa: PLC0415
        st = carb.settings.get_settings()
        st.set("/physics/updateToUsd", False)              # nothing is written back to USD: poses are read from PhysX
        st.set("/physics/updateVelocitiesToUsd", False)
        st.set_bool("/physics/suppressReadback", False)    # GPU poses read back to the CPU actors (the lane server does it)
        self.carb = st
        self.simi = omni.physx.get_physx_simulation_interface()
        self.px = omni.physx.get_physx_interface()
        spec = importlib.util.spec_from_file_location("lab_body_rules", str(self.lab / "robots" / "lab_autonomy" / "body_rules.py"))
        self.BR = None
        if spec and spec.loader and (self.lab / "robots" / "lab_autonomy" / "body_rules.py").exists():
            self.BR = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.BR)

    def close(self):
        try:
            self.app.close()
        except Exception:   # noqa: BLE001
            pass

    def _pose(self, path):
        r = self.px.get_rigidbody_transformation(path)
        if not r or not r.get("ret_val"):
            return None
        p, q = r["position"], r["rotation"]
        return (float(p[0]), float(p[1]), float(p[2])), (float(q[0]), float(q[1]), float(q[2]), float(q[3]))

    def run(self, task_dir: Path, condition: str | None, secs: float, settle_s: float, tol_mm: float, lift_mm: float = 0.0) -> dict:
        import numpy as np   # noqa: PLC0415
        import tasks.kit as K   # noqa: PLC0415
        from pxr import Gf, PhysicsSchemaTools as PST, PhysxSchema, Sdf, Usd, UsdGeom, UsdPhysics, UsdUtils   # noqa: PLC0415
        from tasks.kit import dressing   # noqa: PLC0415
        from tasks.kit.stage import write_stage   # noqa: PLC0415
        t0 = time.time()
        task_dir = Path(task_dir)
        res = {"task": task_dir.name, "condition": condition, "ok": False, "bodies": [], "not_covered": {}, "secs": secs,
               "settle_s": settle_s}
        stage = sid = None
        try:
            t = K.load(task_dir)
            cond = condition or start_condition(t)
            res["condition"] = cond
            res["task_physics_hz"] = t.get("physics_hz")
            res["not_covered"]["deformable_or_particle"] = int(bool(t.get("particles") or t.get("deformables")))
            dressing.ensure(task_dir)
            setting_text = (task_dir / K.SETTING).read_text()
            lay = nominal_layout(t, cond)
            kit = OC.kit_params(t, cond, lay, setting_text)
            sp = write_stage(t, task_dir, kit, self.work / "stages" / t["id"], self.lab)
            stage = Usd.Stage.Open(str(sp))
            cache = UsdUtils.StageCache.Get()
            sid = cache.Insert(stage).ToLongInt()
            scene = next((p for p in stage.Traverse() if p.IsA(UsdPhysics.Scene)), None)
            if scene is None:
                raise RuntimeError("no PhysicsScene")
            with Usd.EditContext(stage, stage.GetSessionLayer()):
                for arm in ARMS:   # the robot ABSENT (the cell's static parts stay)
                    q = stage.GetPrimAtPath(arm)
                    if q and q.IsValid():
                        q.SetActive(False)
                xfe = scene.GetAttribute("physxScene:enableExternalForcesEveryIteration")
                if xfe and xfe.HasAuthoredValue():
                    res["xfe"] = f"{bool(xfe.Get())} (authored)"
                else:   # the openyam_bench server's rule: True unless the stage authors it
                    scene.CreateAttribute("physxScene:enableExternalForcesEveryIteration", Sdf.ValueTypeNames.Bool).Set(True)
                    res["xfe"] = "True (set as the server does)"
                rule = self.BR.scene_rule(scene) if self.BR else None
                if rule is not None:
                    rec = self.BR.apply(stage, rule)
                    res["body_rule"] = {k: (v if k != "instance_proxies" else len(v)) for k, v in rec.items()}
            hz = int(scene.GetAttribute("physxScene:timeStepsPerSecond").Get() or 60)
            a_min = scene.GetAttribute("physxScene:minPositionIterationCount")
            a_max = scene.GetAttribute("physxScene:maxPositionIterationCount")
            res["scene"] = {"hz": hz, "min_pos_iters": int(a_min.Get()) if a_min and a_min.HasAuthoredValue() else None,
                            "max_pos_iters": int(a_max.Get()) if a_max and a_max.HasAuthoredValue() else None,
                            "gpu_dynamics": bool(scene.GetAttribute("physxScene:enableGPUDynamics").Get()),
                            "solver": str(scene.GetAttribute("physxScene:solverType").Get()),
                            "robot": "absent (left_arm, right_arm inactive)"}
            res["machine_behaviours"] = machine_behaviours(stage, self.lab)
            # index: bodies, colliders, joints
            pred = Usd.TraverseInstanceProxies(Usd.PrimDefaultPredicate)
            bodies, kin, jointed, colliders, art = {}, set(), set(), {}, []
            for p in Usd.PrimRange.Stage(stage, pred):
                path = str(p.GetPath())
                if p.HasAPI(UsdPhysics.RigidBodyAPI):
                    en = p.GetAttribute("physics:rigidBodyEnabled")
                    if not (en and en.Get() is False):
                        bodies[path] = p
                        k = p.GetAttribute("physics:kinematicEnabled")
                        if k and k.Get():
                            kin.add(path)
                if p.HasAPI(UsdPhysics.ArticulationRootAPI):
                    art.append(path)
                if p.IsA(UsdPhysics.Joint) and not path.startswith("/World/Bench"):
                    j = UsdPhysics.Joint(p)
                    for rel in (j.GetBody0Rel(), j.GetBody1Rel()):
                        for tg in rel.GetTargets():
                            jointed.add(str(tg))
                if p.HasAPI(UsdPhysics.CollisionAPI):
                    ce = p.GetAttribute("physics:collisionEnabled")
                    if not (ce and ce.Get() is False):
                        colliders[path] = p

            def body_of(c):
                q = c
                while q and q != "/":
                    if q in bodies:
                        return q
                    q = q.rsplit("/", 1)[0] or "/"
                return None
            jointed_bodies = {b for b in (body_of(x) for x in jointed) if b}

            def side(c):
                b = body_of(c)
                if c.startswith("/World/Bench"):
                    return "robot-cell"
                if b is None:
                    return "static"
                if b in kin:
                    return "kinematic"
                if b in jointed_bodies:
                    return "jointed"
                return "prop"
            track = [b for b in sorted(bodies) if b not in kin and not b.startswith("/World/Bench")]
            cell_dyn = [b for b in bodies if b.startswith("/World/Bench") and b not in kin and stage.GetPrimAtPath(b).IsActive()]
            res["cell_dynamic_bodies"] = len(cell_dyn)
            res["cell_dynamic_paths"] = cell_dyn[:10]
            if lift_mm:   # positive control only (--lift-mm): every tracked body starts lift_mm higher (a drop)
                with Usd.EditContext(stage, stage.GetSessionLayer()):
                    for b in track:
                        pr = stage.GetPrimAtPath(b)
                        if pr.IsInstanceProxy():
                            continue
                        ops = UsdGeom.Xformable(pr).GetOrderedXformOps()
                        tr = [o for o in ops if o.GetOpType() == UsdGeom.XformOp.TypeTranslate]
                        if tr:
                            v = tr[0].Get()
                            tr[0].Set(type(v)(v[0], v[1], v[2] + lift_mm * 1e-3))
                res["lift_mm"] = lift_mm
            with Usd.EditContext(stage, stage.GetSessionLayer()):
                n_proxy = 0
                for b in track:
                    q = stage.GetPrimAtPath(b)
                    if q.IsInstanceProxy():
                        n_proxy += 1
                        continue
                    PhysxSchema.PhysxContactReportAPI.Apply(q).CreateThresholdAttr().Set(0.0)
                res["bodies_in_instance_proxies"] = n_proxy

            def kind_of(b):
                if b.startswith("/World/Era2/"):
                    return "era2"
                if b in jointed_bodies:
                    return "jointed"
                if b.startswith("/World/Setting/"):
                    return "setting-dynamic"
                return "prop"
            # body-local corners (in the PhysX body frame at t = 0, from the USD world bound at t = 0)
            bbc = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.proxy, UsdGeom.Tokens.guide])
            xc = UsdGeom.XformCache()
            info = {}
            for b in track:
                q = stage.GetPrimAtPath(b)
                rng = bbc.ComputeUntransformedBound(q).ComputeAlignedRange()
                m = xc.GetLocalToWorldTransform(q)
                if rng.IsEmpty():
                    cw = []
                else:
                    lo, hi = rng.GetMin(), rng.GetMax()
                    cw = [list(m.Transform(Gf.Vec3d(x, y, z))) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
                mass = q.GetAttribute("physics:mass")
                info[b] = {"corners_world0": cw, "usd_pos0": list(m.ExtractTranslation()),
                           "usd_rot0": m.RemoveScaleShear().ExtractRotationQuat(),
                           "mass_kg": round(float(mass.Get()), 4) if mass and mass.HasAuthoredValue() else None}
            self.simi.attach_stage(sid)
            try:
                H = 1.0 / hz
                N = int(round(secs * hz))
                i1 = int(round(settle_s * hz))
                ns = max(1, int(round(SLEEP_EVERY_S * hz)))
                B = len(track)
                P = np.zeros((N + 1, B, 3))
                Q = np.zeros((N + 1, B, 4))
                ok_pose = [True] * B
                for i, b in enumerate(track):
                    r = self._pose(b)
                    if r is None:
                        ok_pose[i] = False
                        continue
                    P[0, i], Q[0, i] = r
                SL = []   # (step, [asleep per body])
                pint = [PST.sdfPathToInt(Sdf.Path(b)) for b in track]

                def asleep():
                    return [bool(self.simi.is_sleeping(sid, pi)) for pi in pint]
                SL.append((0, asleep()))
                bidx = {b: i for i, b in enumerate(track)}
                pairs: dict = {}
                for s in range(1, N + 1):
                    self.simi.simulate(H, (s - 1) * H)
                    self.simi.fetch_results()
                    hs, dat = self.simi.get_contact_report()
                    for hd in hs or ():
                        a0, a1 = str(PST.intToSdfPath(hd.actor0)), str(PST.intToSdfPath(hd.actor1))
                        c0, c1 = str(PST.intToSdfPath(hd.collider0)), str(PST.intToSdfPath(hd.collider1))
                        o, n = hd.contact_data_offset, hd.num_contact_data
                        if n <= 0:
                            continue
                        m = min(float(dat[k].separation) for k in range(o, o + n))
                        nz = abs(sum(float(dat[k].normal[2]) for k in range(o, o + n)) / n)
                        for bb, oc in ((a0, c1), (a1, c0)):
                            if bb not in bidx:
                                continue
                            e = pairs.get((bb, oc))
                            if e is None:
                                e = pairs[(bb, oc)] = {"steps": 0, "min_mm": 1e9, "first": s, "last": s, "start_mm": None,
                                                       "nz_sum": 0.0}
                            e["steps"] += 1
                            e["last"] = s
                            e["min_mm"] = min(e["min_mm"], m * 1e3)
                            e["nz_sum"] += nz
                            if s == 1:
                                e["start_mm"] = round(m * 1e3, 4)
                    for i, b in enumerate(track):
                        if ok_pose[i]:
                            r = self._pose(b)
                            if r is None:
                                ok_pose[i] = False
                                continue
                            P[s, i], Q[s, i] = r
                    if s % ns == 0 or s == N:
                        SL.append((s, asleep()))
            finally:
                self.simi.detach_stage()
            # metrics
            dims_cache = {}

            def dims(c):
                if c not in dims_cache:
                    pr = stage.GetPrimAtPath(c)
                    try:
                        rr = bbc.ComputeWorldBound(pr).ComputeAlignedRange()
                        dims_cache[c] = (None if rr.IsEmpty() else sorted(round(float(v) * 1e3, 1) for v in (rr.GetMax() - rr.GetMin())),
                                         pr.GetTypeName())
                    except Exception:   # noqa: BLE001
                        dims_cache[c] = (None, pr.GetTypeName() if pr else None)
                return dims_cache[c]

            def R_of(q):   # PhysX (x, y, z, w)
                x, y, z, w = q
                return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                                 [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                                 [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
            out = []
            rot_check = 0.0
            pos_check = 0.0
            for i, b in enumerate(track):
                if not ok_pose[i]:
                    out.append({"path": b, "kind": kind_of(b), "error": "no PhysX pose"})
                    continue
                d0 = np.linalg.norm(P[:i1 + 1, i] - P[0, i], axis=1) * 1e3
                d1 = np.linalg.norm(P[i1:, i] - P[i1, i], axis=1) * 1e3
                ang = lambda a, c: quat_angle_deg(Q[a, i], Q[c, i])   # noqa: E731
                step = max(1, hz // 48)
                r0 = max((ang(0, k) for k in range(0, i1 + 1, step)), default=0.0)
                r0 = max(r0, ang(0, i1))
                r1 = max((ang(i1, k) for k in range(i1, N + 1, step)), default=0.0)
                r1 = max(r1, ang(i1, N))
                # rotation convention check against USD at t = 0
                uq = info[b]["usd_rot0"]
                ui = uq.GetImaginary()
                rot_check = max(rot_check, quat_angle_deg((ui[0], ui[1], ui[2], uq.GetReal()), tuple(Q[0, i])))
                pos_check = max(pos_check, float(np.linalg.norm(np.array(info[b]["usd_pos0"]) - P[0, i])) * 1e3)
                cw = np.array(info[b]["corners_world0"]) if info[b]["corners_world0"] else None
                cs = cc = 0.0
                if cw is not None:
                    Rb0 = R_of(Q[0, i])
                    cb = (cw - P[0, i]) @ Rb0   # = R0^T (cw - p0) per corner
                    sub = list(range(0, N + 1, step)) + [N]

                    def cpos(k):
                        return cb @ R_of(Q[k, i]).T + P[k, i]
                    C0, C1 = cpos(0), cpos(i1)
                    cs = max(float(np.linalg.norm(cpos(k) - C0, axis=1).max()) for k in sub if k <= i1)
                    cc = max(float(np.linalg.norm(cpos(k) - C1, axis=1).max()) for k in sub if k >= i1)
                    cs = max(cs, float(np.linalg.norm(C1 - C0, axis=1).max())) * 1e3
                    cc = cc * 1e3
                asl = [v[i] for _, v in SL]
                first = next((st for st, v in SL if v[i]), None)
                wakes = sum(1 for k in range(1, len(asl)) if asl[k - 1] and not asl[k])
                parts = []
                for (bb, oc), e in pairs.items():
                    if bb != b:
                        continue
                    dm, ty = dims(oc)
                    parts.append({"other": oc, "owner": OC.owner(oc), "side": side(oc), "type": ty, "dims_mm": dm,
                                  "steps": e["steps"], "min_mm": round(e["min_mm"], 4), "start_mm": e["start_mm"],
                                  "first_s": round(e["first"] / hz, 4), "last_s": round(e["last"] / hz, 4),
                                  "nz": round(e["nz_sum"] / max(1, e["steps"]), 3)})
                parts.sort(key=lambda q: -q["steps"])
                lastn = min(hz, N)
                rec = {"path": b, "name": b.replace("/World/Props/", "").replace("/World/Setting/", "setting:").replace("/World/Era2/", "era2:"),
                       "kind": kind_of(b), "mass_kg": info[b]["mass_kg"],
                       "settle_mm": round(float(d0.max()), 4), "settle_at_mm": round(float(d0[-1]), 4),
                       "creep_mm": round(float(d1.max()), 4), "creep_end_mm": round(float(d1[-1]), 4),
                       "settle_dz_mm": round(float((P[i1, i, 2] - P[0, i, 2]) * 1e3), 4),
                       "creep_dz_mm": round(float((P[N, i, 2] - P[i1, i, 2]) * 1e3), 4),
                       "settle_deg": round(r0, 4), "creep_deg": round(r1, 4),
                       "corner_settle_mm": round(cs, 4), "corner_creep_mm": round(cc, 4),
                       "rate_last_mm_s": round(float(np.linalg.norm(P[N, i] - P[N - lastn, i]) * 1e3 * hz / lastn), 4),
                       "total_mm": round(float((np.linalg.norm(P[:, i] - P[0, i], axis=1)).max() * 1e3), 4),
                       "asleep_end": bool(asl[-1]), "asleep_frac": round(sum(asl) / len(asl), 3),
                       "first_asleep_s": None if first is None else round(first / hz, 3), "wakes": wakes,
                       "start_overlap": any((q["start_mm"] is not None and q["start_mm"] < -0.05) for q in parts),
                       # world poses (m; quaternion w, x, y, z) at 0, at the settle time and at the end: the settled
                       # pose is what a start pose AT rest would author (detail / private file only, never aggregated)
                       "pose0": {"at": [round(float(v), 6) for v in P[0, i]], "wxyz": [round(float(Q[0, i, k]), 6) for k in (3, 0, 1, 2)]},
                       "pose_settled": {"at": [round(float(v), 6) for v in P[i1, i]], "wxyz": [round(float(Q[i1, i, k]), 6) for k in (3, 0, 1, 2)]},
                       "pose_end": {"at": [round(float(v), 6) for v in P[N, i]], "wxyz": [round(float(Q[N, i, k]), 6) for k in (3, 0, 1, 2)]},
                       "partners": parts[:8]}
                rec["pass"] = body_pass(rec, tol_mm)
                out.append(rec)
            res["bodies"] = [b for b in out if "error" not in b]
            res["bodies_no_pose"] = [b["path"] for b in out if "error" in b]
            res["rot_convention_check_deg"] = round(rot_check, 4)
            res["pos_check_mm"] = round(pos_check, 4)   # PhysX pose at t = 0 vs the USD world pose (lift excluded)
            res["pass"] = all(b["pass"] for b in res["bodies"])
            res["steps"] = N
            res["ok"] = True
        except Exception as ex:   # noqa: BLE001
            res["error_type"] = type(ex).__name__
            res["error"] = str(ex)[:500]
        finally:
            if sid is not None:
                try:
                    UsdUtils.StageCache.Get().Erase(Usd.StageCache.Id.FromLongInt(sid))
                except Exception:   # noqa: BLE001
                    pass
            stage = None
        res["seconds"] = round(time.time() - t0, 1)
        return res


# ------------------------------------------------------------------------------------------------ main
_OUT = sys.stdout


def say(*a) -> None:
    print(*a, file=_OUT, flush=True)


def _silence(log: str = os.devnull) -> None:
    """USD and Isaac write to fd 1 / 2 lines that name prims and files: both go to `log` (/dev/null in the aggregate
    and private modes; a log file under --work in --detail); the tool prints on a saved copy of stdout."""
    global _OUT
    sys.stdout.flush()
    sys.stderr.flush()
    _OUT = os.fdopen(os.dup(1), "w")
    null = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    os.dup2(null, 1)
    os.dup2(null, 2)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("packages", nargs="*", help="task package dirs (tasks/<TID>)")
    ap.add_argument("--list", default="", help="a file of package dirs, one per line (added to the positional ones)")
    ap.add_argument("--tasks-dir", default="", help="with --select: pick the packages from this tasks dir")
    ap.add_argument("--select", choices=("exposed", "others", "all"), default="",
                    help="exposed = every package any lineage exam in this checkout names; others = every other one")
    ap.add_argument("--lab", required=True, help="the lab tree (scenes/stage PhysicsScene + robots/openyam_cell.usda)")
    ap.add_argument("--work", required=True, help="scratch dir for the episode stages")
    m = ap.add_mutually_exclusive_group(required=True)
    m.add_argument("--detail", action="store_true", help="per-body detail (NON-sealed packages only)")
    m.add_argument("--aggregate", action="store_true", help="counts only (sealed packages)")
    ap.add_argument("--private-out", default="", help="the per-body detail ONLY to this file (0600); stdout as --aggregate")
    ap.add_argument("--json-out", default="", help="--detail: per-package JSON lines to this file")
    ap.add_argument("--secs", type=float, default=SECS)
    ap.add_argument("--settle", type=float, default=SETTLE_S)
    ap.add_argument("--tol-mm", type=float, default=TOL_MM)
    ap.add_argument("--conditions", choices=("all", "nominal"), default="all",
                    help="all = every condition of the task at its nominal start (default); nominal = the nominal one only")
    ap.add_argument("--lift-mm", type=float, default=0.0,
                    help="positive control only (--detail): every tracked body starts this much higher (a drop)")
    a = ap.parse_args(argv)
    if a.lift_mm and not a.detail:
        ap.error("--lift-mm is a --detail control")
    counts_only = a.aggregate or bool(a.private_out)
    if a.private_out and a.detail:
        ap.error("--private-out prints aggregates only: use it with --aggregate")
    Path(a.work).mkdir(parents=True, exist_ok=True)
    _silence() if counts_only else _silence(str(Path(a.work) / "isaac.log"))
    try:
        return _run(a, counts_only)
    except Exception as ex:   # noqa: BLE001
        say(f"restcheck: failed ({type(ex).__name__ if _SAFE_TYPE.match(type(ex).__name__) else 'other'})"
            + ("" if counts_only else f": {ex}"))
        return 3


def _run(a, counts_only: bool) -> int:
    pk = [Path(p) for p in a.packages]
    if a.list:
        pk += [Path(x.strip()) for x in Path(a.list).read_text().splitlines() if x.strip()]
    if a.select:
        pk += OC.select(Path(a.tasks_dir or REPO / "tasks"), a.select, REPO)
    if not pk:
        say("restcheck: no packages")
        return 2
    work = Path(a.work)
    run_dir = Path(tempfile.mkdtemp(prefix="rest-", dir=str(work))) if counts_only else work
    rs = Rester(Path(a.lab), run_dir, quiet=counts_only)
    results = []
    jf = open(a.json_out, "a") if (a.json_out and not counts_only) else None
    t0 = time.time()
    try:
        import tasks.kit as K   # noqa: PLC0415
        for i, d in enumerate(pk, 1):
            try:
                conds = list(K.load(Path(d)).get("conditions") or []) if a.conditions == "all" else [None]
            except Exception:   # noqa: BLE001 - the run itself reports the failure
                conds = [None]
            for c in conds or [None]:
                r = rs.run(d, c, a.secs, a.settle, a.tol_mm, a.lift_mm)
                results.append(r)
                if not counts_only:
                    say(detail_text([r], a.tol_mm))
                    if jf:
                        jf.write(json.dumps(r) + "\n")
                        jf.flush()
            if counts_only:
                say(f"restcheck: ran {i} of {len(pk)} ({time.time() - t0:.0f} s)")
    finally:
        if jf:
            jf.close()
        if a.private_out:
            write_private(Path(a.private_out), results)
        if counts_only:
            shutil.rmtree(run_dir, ignore_errors=True)
        agg = aggregate(results, a.tol_mm)
        say(aggregate_text(agg, a.tol_mm, a.secs, a.settle))
        if a.private_out:
            say("restcheck: per-body detail written to the private file (0600)")
        _OUT.flush()
        rs.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
