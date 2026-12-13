#!/usr/bin/env python3
"""One-command "train a new skill" entry point for the Neural Net Factory.

  python3 -m nets.train_skill --list-skills
  python3 -m nets.train_skill --scaffold --skill r4-arm-bat --embodiment lab-arm-h1 --engine physx-960 --out DIR
  python3 -m nets.train_skill --validate DIR/r4-arm-bat/skill_spec.json
  python3 -m nets.train_skill --dry-run --spec DIR/r4-arm-bat/skill_spec.json [--json]
  python3 -m nets.train_skill --dry-run --skill r4-arm-bat --embodiment lab-arm-h1 --engine physx-960
  python3 -m nets.train_skill --register SPEC --result RESULT.json [--factory-dir DIR]
  python3 -m nets.train_skill --smoke --out DIR          # fast deterministic end-to-end toy cycle (< 1 s)

The pipeline (docs/reference/factory/PIPELINE.md): teacher (privileged oracle / reward) -> BC / DAgger / RL ->
contact & force audit + frames + clean re-run -> card -> registry -> Jane selects & hands off. --validate enforces:
D103 (no limits, clamps, bounds, rate limits or e-stop latches in the model, simulator or server; limits only in
`controls_layer`), prereg Amendment 26 (training / dev / eval seed streams never overlap gate or held-out report
seeds, including the T1350 gate streams), evidence-class consistency (PhysX 960 Hz only on the lab arm through ABI
v1 at 240 Hz; every stand-in net debug_only), and the schema of the spec. Standard library only; never touches a
box: --dry-run only prints the commands.
"""
import os
import sys

if __name__ == "__main__" and not __package__:  # run as a file: never let nets/ shadow the stdlib `select`
    _here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != _here]
    sys.path.insert(0, os.path.dirname(_here))
    __package__ = "nets"

import argparse  # noqa: E402
import hashlib  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import random  # noqa: E402
import re  # noqa: E402

from nets import cards as cardmod  # noqa: E402
from nets._registry import (STANDIN_BANNER, factory_dir, load_registry, load_schema, validate as schema_validate)  # noqa: E402

SPEC_VERSION = "nets-skill-spec/1"

EMBODIMENTS = {
    "lab-arm-6dof-gripper": "the lab's 6-joint left arm with the closed gripper (the T1350 PhysX cell)",
    "lab-arm-6dof-blocker": "the lab arm with the stand-in foam blocker mounted on the hand (r1l13)",
    "lab-arm-6dof-democup": "the lab arm with the demo cup (rust:cupcatch@0.5)",
    "lab-arm-6dof-r2cup-bracket": "the lab arm with the trainer's R2 cup on a 90 deg hand bracket",
    "lab-arm-h1": "H1: a paddle held in the closed gripper (library plan M1; planned)",
    "lab-arm-h2": "H2: a tool mounted on the hand / flange, gripper removed (library plan M4; planned)",
    "standin-3axis-cup": "stand-in 3-axis Cartesian stage carrying a cup (debug only)",
    "standin-3axis-paddle": "stand-in 3-axis Cartesian stage with a mounted paddle (debug only)",
}
ENGINES = {"physx-960": "lab server PhysX world at 960 Hz, lab-l13 @ 9ddb6bf (the reported / filmed truth)",
           "mujoco": "MuJoCo (the second engine; the training twin)"}
PLANNED_SKILLS = {  # arm-paddle-and-library-plan.md 2.1
    "park-hold": "safe static hold / neutral posture", "r1-stop": "rolling-ball intercept and 1 s hold",
    "r2-catch": "tossed-ball intercept and absorption", "r4-hit": "single bat-to-target paddle strike",
    "r5-keepup": "vertical paddle bounce regulation", "r6a-rally": "repeated wall-rally return",
    "recover": "disturbance recovery and safe recenter"}

# Amendment 26: never tune on gate seeds. Known gate / report-only streams (T1350, r1-exam.md, prereg).
KNOWN_GATE_RANGES = {"T1350 gate episodes (G-D5 / G-D6)": (980000, 980087),
                     "T1350 fresh generalization episodes (report only)": (982000, 982087)}
TUNABLE_STREAMS = ("train_stream", "dev", "eval_stream")
PROTECTED_STREAMS = ("gate", "heldout_report")
LIMIT_KEY = re.compile(r"(limit|clamp|bound|e_?stop|latch|saturat|max_vel|max_acc|max_torque|max_force|"
                       r"rate_lim|workspace_box|hard_stop)", re.I)
ALLOWED_LIMIT_SECTIONS = ("controls_layer", "judge")
FORBIDDEN_LIMIT_SECTIONS = ("model_limits", "sim_limits", "server_limits")


def evidence_class_for(embodiment_id, engine):
    if embodiment_id.startswith("standin-"):
        return "STANDIN_3AXIS_STAGE"
    return "LAB_ARM_PHYSX_960HZ" if engine == "physx-960" else "LAB_ARM_MUJOCO"


def mlp_params(obs_dim, hidden, act_dim):
    dims = [obs_dim] + list(hidden) + [act_dim]
    return sum(dims[i] * dims[i + 1] + dims[i + 1] for i in range(len(dims) - 1))


def net_slug(skill):
    return re.sub(r"[^a-z0-9]+", "", skill.split("-", 1)[0]) + re.sub(r"[^a-z0-9-]", "", skill.split("-", 1)[-1])


# ---------------------------------------------------------------- scaffold
def scaffold_spec(skill, embodiment, engine, family=None):
    ev = evidence_class_for(embodiment, engine)
    standin = ev == "STANDIN_3AXIS_STAGE"
    lib = skill.split("-arm-")[0] if "-arm-" in skill else skill
    return {
        "spec_version": SPEC_VERSION,
        "skill_id": skill,
        "net_id_prefix": net_slug(skill),
        "summary": "TODO: one sentence on what the skill does and how success is judged",
        "embodiment_id": embodiment,
        "engine": engine,
        "evidence_class": ev,
        "debug_only": standin,
        "abi": "v1",
        "teacher": {"kind": "privileged_scripted_expert",
                    "description": "TODO: the privileged oracle / scripted expert (reads the exact ball state) or "
                                   "the reward the RL stage optimises",
                    "privileged_inputs": ["exact ball state"]},
        "student": {"arch": "mlp", "obs_dim": 136, "hidden": [256, 256], "act_dim": 2, "activation": "tanh",
                    "max_params": 120000, "decision_hz": 50, "tick_hz": 240 if engine == "physx-960" else 480},
        "recipe": {"algo": "bc+dagger+es", "family": family or "r1-trap", "bc_steps": 102400, "dagger_rounds": 6,
                   "es_minutes": 20, "n_envs": 256, "history": 24, "est_window": 0.3, "act_delay": "0,0.02",
                   "seeds": [0, 1, 2], "dyn_commit": "TODO: dyn commit to train at"},
        "seeds": {"train_stream": [10000, 19999], "dev": [20000, 29999], "eval_stream": [90000, 90999],
                  "gate": [980000, 980087], "heldout_report": [982000, 982087]},
        "controls_layer": {"joint_range_margin_deg": 3, "torque_ceiling_Nm": [28, 28, 28, 7, 7, 7],
                           "ik": "lm, WE=10, WZ=5", "note": "every bound lives here (D103) and is also judged"},
        "model_limits": {}, "sim_limits": {}, "server_limits": {},
        "judge": {"attempts": 384, "latencies_ms": [0, 20], "contact_audit": True, "frames": True,
                  "clean_repro": True, "force_judge_N": 69},
        "handoff": {"library_skill": lib,
                    "preconditions": "TODO: activation predicate (e.g. ball airborne, approaching the strike plane)",
                    "exit_conditions": "TODO: exit / handoff predicate (e.g. post-impact ball moving away)",
                    "blend_ms_default": 40, "warm_start_supported": False},
    }


SPEC_REQUIRED = {"spec_version": str, "skill_id": str, "embodiment_id": str, "engine": str, "evidence_class": str,
                 "debug_only": bool, "abi": str, "teacher": dict, "student": dict, "recipe": dict, "seeds": dict,
                 "controls_layer": dict, "model_limits": dict, "sim_limits": dict, "server_limits": dict,
                 "judge": dict, "handoff": dict}


# ---------------------------------------------------------------- validate
def _overlap(a, b):
    return a[0] <= b[1] and b[0] <= a[1]


def _limit_keys(o, path=""):
    out = []
    if isinstance(o, dict):
        for k, v in o.items():
            p = f"{path}.{k}" if path else k
            if LIMIT_KEY.search(k):
                out.append(p)
            out += _limit_keys(v, p)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            out += _limit_keys(v, f"{path}[{i}]")
    return out


def validate_spec(spec):
    """Return (errors, warnings)."""
    err, warn = [], []
    for k, t in SPEC_REQUIRED.items():
        if k not in spec:
            err.append(f"schema: missing key {k!r}")
        elif not isinstance(spec[k], t):
            err.append(f"schema: {k!r} must be {t.__name__}")
    if err:
        return err, warn
    if spec["spec_version"] != SPEC_VERSION:
        err.append(f"schema: spec_version must be {SPEC_VERSION}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", spec["skill_id"]):
        err.append("schema: skill_id must be lowercase letters, digits and dashes")
    if spec["embodiment_id"] not in EMBODIMENTS:
        err.append(f"schema: unknown embodiment {spec['embodiment_id']!r} (known: {', '.join(EMBODIMENTS)})")
    if spec["engine"] not in ENGINES:
        err.append(f"schema: unknown engine {spec['engine']!r} (known: {', '.join(ENGINES)})")
    if err:
        return err, warn
    # evidence class
    want = evidence_class_for(spec["embodiment_id"], spec["engine"])
    if spec["evidence_class"] != want:
        err.append(f"evidence: {spec['embodiment_id']} on {spec['engine']} is {want}, not {spec['evidence_class']} "
                   "(a stand-in or MuJoCo net is never labelled PhysX 960 Hz)")
    if want == "STANDIN_3AXIS_STAGE" and spec["debug_only"] is not True:
        err.append("evidence: every stand-in stage net must be debug_only: true (" + STANDIN_BANNER + ")")
    if want != "STANDIN_3AXIS_STAGE" and spec["debug_only"]:
        warn.append("evidence: debug_only on a lab-arm spec keeps it out of production selection")
    if spec["engine"] == "physx-960":
        if spec["abi"] != "v1":
            err.append("abi: a PhysX 960 Hz lab-arm skill runs in the lab-server hook through runtime ABI v1")
        if spec["student"].get("tick_hz") != 240:
            err.append("abi: the T1350 lab hook calls skills at 240 Hz (tick_hz must be 240)")
    # D103
    for sec in FORBIDDEN_LIMIT_SECTIONS:
        if spec[sec]:
            err.append(f"D103: {sec} must be empty: no limits in the robot model, simulator or server "
                       f"(found {sorted(spec[sec])}); put them in controls_layer")
    for p in _limit_keys({k: v for k, v in spec.items() if k not in ALLOWED_LIMIT_SECTIONS + FORBIDDEN_LIMIT_SECTIONS}):
        err.append(f"D103: limit-like key {p!r} outside controls_layer / judge")
    # Amendment 26 seed separation
    seeds = spec["seeds"]
    for k in TUNABLE_STREAMS + PROTECTED_STREAMS:
        v = seeds.get(k)
        if k in ("train_stream", "gate") and v is None:
            err.append(f"seeds: {k} range required")
        if v is not None and not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, int) for x in v)
                                  and v[0] <= v[1]):
            err.append(f"seeds: {k} must be [lo, hi] integers")
    if err:
        return err, warn
    protected = {f"spec {k}": tuple(seeds[k]) for k in PROTECTED_STREAMS if seeds.get(k)}
    protected.update(KNOWN_GATE_RANGES)
    for k in TUNABLE_STREAMS:
        if seeds.get(k):
            for name, rng in protected.items():
                if _overlap(seeds[k], rng):
                    err.append(f"Amendment 26: seeds.{k} {seeds[k]} overlaps {name} {list(rng)}: never train or "
                               "tune on gate / held-out seeds")
    if seeds.get("gate") and seeds.get("heldout_report") and _overlap(seeds["gate"], seeds["heldout_report"]):
        err.append("Amendment 26: gate and heldout_report seed streams overlap")
    # student budget
    st = spec["student"]
    try:
        n = mlp_params(int(st["obs_dim"]), [int(h) for h in st["hidden"]], int(st["act_dim"]))
        if n > int(st.get("max_params", 120000)):
            err.append(f"budget: {n:,} policy params > max_params {st.get('max_params', 120000):,}")
        elif n > 100000:
            warn.append(f"budget: {n:,} params, above the plan's 100k guide (carded nets run 86k-107k)")
    except (KeyError, TypeError, ValueError):
        err.append("schema: student needs integer obs_dim, hidden [..], act_dim")
    if not spec["judge"].get("contact_audit") or not spec["judge"].get("frames") or not spec["judge"].get("clean_repro"):
        err.append("pipeline: judge.contact_audit, judge.frames and judge.clean_repro must all be true")
    for k in ("preconditions", "exit_conditions"):
        if not spec["handoff"].get(k):
            err.append(f"handoff: {k} required (Jane's selector reads it)")
    todo = [p for p, v in _walk_str(spec) if v.startswith("TODO")]
    if todo:
        warn.append(f"spec still has TODO fields: {', '.join(todo)}")
    return err, warn


def _walk_str(o, p=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from _walk_str(v, f"{p}.{k}" if p else k)
    elif isinstance(o, str):
        yield p, o


# ---------------------------------------------------------------- dry run: the exact pipeline commands
def pipeline(spec):
    """Ordered (stage, command) pairs for teacher -> BC / DAgger -> audit -> card -> registry -> selection."""
    r, st, j, s = spec["recipe"], spec["student"], spec["judge"], spec["seeds"]
    skill, eng, emb = spec["skill_id"], spec["engine"], spec["embodiment_id"]
    pre = spec.get("net_id_prefix") or net_slug(skill)
    commit = r.get("dyn_commit") or "<dyn commit>"
    commit = "<dyn commit>" if commit.startswith("TODO") else commit
    wt = f"<git worktree of dyn {commit}>/train"
    backend = "cpu" if emb.startswith("standin-") else "arm"
    hidden = ",".join(str(h) for h in st["hidden"])
    lat = ",".join(f"{x / 1000:g}" for x in j.get("latencies_ms", [0, 20]))
    steps = [("0 validate", f"timeout 60 python3 -m nets.train_skill --validate <spec.json>   # D103, Amendment 26, "
                            "evidence class, ABI v1, budget")]
    steps.append(("1 teacher card (audit the world and the teacher BEFORE training)",
                  f"cd {wt} && timeout 3600 python tools/eval_policy.py <teacher run dir> --backend {backend} "
                  f"--labels expert,zero --latencies {lat} --n 128 --attempts {j.get('attempts', 384)} "
                  f"--seed {s['dev'][0] if s.get('dev') else s['train_stream'][0]}   # dev stream only"))
    for seed in r.get("seeds", [0]):
        name = f"{pre}-s{seed}"
        algo = r.get("algo", "bc+dagger+es")
        es = f"--algo es --es_P 16 --es_R 8 --es_sigma 0.005 --es_lr 0.001 --minutes {r.get('es_minutes', 20)}" \
            if "es" in algo.split("+") else "--algo ppo --minutes 0"
        steps.append((f"2 BC / DAgger{' + ES' if 'es' in algo else ''} seed {seed} (MuJoCo twin, train stream "
                      f"{s['train_stream'][0]}+)",
                      f"cd {wt} && timeout 7200 python train_ppo.py --family {r.get('family', 'r1-trap')} {es} "
                      f"--device cpu --backend {backend} --n {r.get('n_envs', 256)} --threads 2 --hidden {hidden} "
                      f"--seed {seed} --bc_steps {r.get('bc_steps', 102400)} --dagger_rounds {r.get('dagger_rounds', 6)} "
                      f"--history {r.get('history', 24)} --est_window {r.get('est_window', 0.3)} "
                      f"--act_delay {r.get('act_delay', '0,0.02')} --eval_attempts 640 --eval_n 256 "
                      f"--eval_latencies {lat} --name {name}"))
        steps.append((f"3a card seed {seed} (exact mode, eval stream {s['eval_stream'][0]}+)" if s.get("eval_stream")
                      else f"3a card seed {seed}",
                      f"cd {wt} && DYN_POLICY_EXACT=1 DYN_EXPERT_EXACT=1 timeout 3600 python tools/eval_policy.py "
                      f"runs/{name} --backend {backend} --labels trained,expert,zero --latencies {lat} --n 128 "
                      f"--attempts {j.get('attempts', 384)} --out card_exact_{j.get('attempts', 384)}.json"))
        if backend == "arm":
            steps.append((f"3b contact & force audit + frames seed {seed}",
                          f"cd {wt} && timeout 3600 python tools/arm_audit.py runs/{name} --who trained --lib "
                          f"--attempts 128 --out runs/{name}/aud_trained   # then LOOK at frames_trained.png"))
        else:
            steps.append((f"3b contact audit + frames seed {seed}",
                          "the world's own audit_only mode + recorded frames (e.g. tools/train_wall.py --audit_only); "
                          "stand-in: debug only"))
        steps.append((f"3c clean re-run seed {seed}",
                      f"git -C <dyn repo> worktree add <clean dir> {commit} && cd <clean dir>/train "
                      f"&& DYN_POLICY_EXACT=1 timeout 3600 python tools/eval_policy.py <copy of runs/{name}> --backend "
                      f"{backend} --labels trained --latencies {lat} --n 128 --attempts {j.get('attempts', 384)}   "
                      "# every judged field must equal the card"))
    if eng == "physx-960":
        steps.append(("4a export through runtime ABI v1 (obs[136] -> cmd[20], 240 Hz lab-server hook)",
                      f"cd {wt} && timeout 600 python export/r1_runtime.py runs/{pre}-s0   # per-skill exporter; "
                      "freeze the object and record its sha256"))
        steps.append(("4b PhysX 960 Hz card on lab-l13 9ddb6bf (box gate, gate seeds judged ONCE, never tuned on)",
                      "R=scripts/dyn-boxgate.sh; $R preflight <box>; $R ship <box> <sha>; $R run <box> <sha> "
                      f"{pre}0 <plan.json>; $R pull <box> {pre}0; timeout 600 python3 -m tasks.kit.dyn.gates verdict "
                      f"--gate <gate> <box dir>/{pre}0 --json <out>; timeout 600 python3 -m tasks.kit.dyn.gates judge "
                      f"<box dir>/{pre}0 --json <judge.json>"))
        steps.append(("4c PhysX contact audit + frames + plates",
                      "timeout 3600 python3 dyn/audit/contact_audit.py <box dir>/<tag>   # 35 pairs; frame sheet "
                      "looked at; HD plates from the audited att*.json.gz only"))
    steps.append(("5 card + registry entry",
                  "timeout 120 python3 -m nets.train_skill --register <spec.json> --result <result.json>   # writes "
                  "docs/reference/factory/cards/nets/<net_id>.md and the REGISTRY.json entry"))
    steps.append(("6 checks", "PYTHONPATH=. timeout 60 python3 -m unittest discover -s nets/tests && timeout 100 bash "
                              "research/audit.sh docs/reference/factory/cards/nets/<net_id>.md "
                              "docs/reference/factory/REGISTRY.json   # 0 hits"))
    steps.append(("7 Jane selects", f"timeout 30 python3 -m nets.select --skill {skill} --engine {eng} --best"))
    steps.append(("8 handoff gate before any multi-skill claim (PhysX 960 Hz, 240 Hz SkillMux)",
                  "T-H1 bumpless continuity (30 mid-motion switches, torque jump <= 4 N m), T-H2 tracker continuity "
                  "(valid action within 2 ticks), T-H3 functional chain (paired seeds, 24+ episodes), T-H4 "
                  "anti-chatter (<= 2 switches / s); SkillMux is designed, not built"))
    return steps


# ---------------------------------------------------------------- register
RESULT_REQUIRED = ("net_id", "checkpoint", "arch", "scores", "judge", "data", "latency_ms", "recipe", "claim_status")


def build_entry(spec, res):
    for k in RESULT_REQUIRED:
        if k not in res:
            raise ValueError(f"result: missing {k!r}")
    ev = evidence_class_for(spec["embodiment_id"], spec["engine"])
    standin = ev == "STANDIN_3AXIS_STAGE"
    j = res["judge"]
    passed = all(str(j.get(k, {}).get("status", "")).startswith("pass") for k in ("audit", "frames", "clean_repro"))
    claim = "debug-only" if standin else res["claim_status"]
    if claim in ("accepted", "awaiting-physx") and not passed:
        raise ValueError("register: claim status needs audit, frames and clean re-run all 'pass' (PIPELINE.md)")
    if ev == "LAB_ARM_PHYSX_960HZ" and claim == "accepted" and not res.get("physx_card"):
        raise ValueError("register: a PhysX 960 Hz claim needs result.physx_card (the box verdict / judge file)")
    sc = res["scores"]
    eligible = bool(res.get("eligible", False)) and not standin and passed
    nid = res["net_id"]
    learned = res.get("kind", "learned_mlp") == "learned_mlp"
    a = res["arch"]
    e = {
        "id": f"{spec['skill_id']}/{('learned-' if learned else '') + nid}", "net_id": nid,
        "skill_id": spec["skill_id"], "kind": "learned_mlp" if learned else "compiled_rust_reflex",
        "row_class": "learned_net" if learned else "compiled_reference", "name": res.get("name", nid),
        "evidence_class": ev, "debug_only": standin, "claim_status": claim,
        "claim_note": res.get("claim_note", ""), "status": res.get("status", claim),
        "eligible": eligible, "production_selectable": eligible and not standin, "in_jane_library": False,
        "embodiment_id": spec["embodiment_id"], "embodiment": EMBODIMENTS[spec["embodiment_id"]],
        "engine": spec["engine"], "target_engine": "physx" if spec["engine"] == "physx-960" else "mujoco",
        "physics_hz": 960 if spec["engine"] == "physx-960" else res.get("physics_hz", 2000),
        "card": f"cards/nets/{nid}.md", "skill_card": res.get("skill_card", "cards/" + spec["skill_id"] + ".md"),
        "skill_summary": spec.get("summary", ""), "stage": res.get("stage", ENGINES[spec["engine"]]),
        "evidence_note": {"LAB_ARM_PHYSX_960HZ": "The lab's 6-joint arm in the lab server's PhysX world at 960 Hz.",
                          "LAB_ARM_MUJOCO": "The lab arm's model in MuJoCo. Not a PhysX result.",
                          "STANDIN_3AXIS_STAGE": "A stand-in 3-axis stage. Not the lab arm."}[ev],
        "arch": dict(summary=a.get("summary", f"MLP {' -> '.join(map(str, a['layers']))}"), layers=a["layers"],
                     params=mlp_params(a["layers"][0], a["layers"][1:-1], a["layers"][-1]),
                     param_breakdown=a.get("param_breakdown", "computed from layers"),
                     hidden_activation=a.get("hidden_activation", "tanh"),
                     output_activation=a.get("output_activation", "linear"), dtype=a.get("dtype", "float32"),
                     normalizer=a.get("normalizer")) if learned else dict(summary=a["summary"], params=0,
                                                                          objects=a.get("objects", [])),
        "io": res.get("io") or dict(inputs=f"{spec['student']['obs_dim']} observation inputs",
                                     outputs=f"{spec['student']['act_dim']} action outputs",
                                     action_interface=json.dumps(spec["controls_layer"])),
        "teacher": spec["teacher"]["description"],
        "recipe": dict(algo=spec["recipe"]["algo"], commit=spec["recipe"].get("dyn_commit"),
                       doc=res["recipe"].get("doc"), train_command=res["recipe"]["train_command"],
                       command_provenance=res["recipe"].get("command_provenance", "recorded by the training run")),
        "data": dict(samples=res["data"].get("samples"), samples_source=res["data"].get("samples_source", "result.json"),
                     train_wall_s=res["data"].get("train_wall_s"),
                     wall_clock_source=res["data"].get("wall_clock_source", "result.json")),
        "checkpoint": res["checkpoint"],
        "judge": dict(headline=res.get("headline", f"Learned 0 ms / 20 ms: {sc.get('score_0ms')} / {sc.get('score_20ms')}; "
                                                    f"teacher {sc.get('teacher_0ms')} / {sc.get('teacher_20ms')}."),
                      cards=j.get("cards", []), audit=j["audit"], frames=j["frames"], clean_repro=j["clean_repro"]),
        "limits": res.get("limits") or ["not yet characterised"],
        "handoff": dict(library_skill=spec["handoff"]["library_skill"], preconditions=spec["handoff"]["preconditions"],
                        exit_conditions=spec["handoff"]["exit_conditions"],
                        warm_start_supported=bool(spec["handoff"].get("warm_start_supported", False)),
                        blend_ms_default=spec["handoff"].get("blend_ms_default", 40), verified_handoff_pairs=[],
                        handoff_tests="not run (T-H1..T-H4)", abi_v1_export=bool(res.get("abi_v1_export", False)),
                        jane_selector_compatible=not standin,
                        selector_note="debug-only stand-in: nets.select refuses it unless --allow-debug" if standin
                        else "selectable by metadata"),
        "cards": {c["name"]: {"file": {"path": c["path"], "sha256": c["sha256"]}} for c in j.get("cards", [])},
        "registered_by": "nets.train_skill",
        "provenance": [f"Registered by `python3 -m nets.train_skill --register` from spec `{spec['skill_id']}`."],
    }
    if learned:
        e["net"] = dict(file=res["checkpoint"]["path"], sha256=res["checkpoint"]["sha256"], layers=a["layers"],
                        hidden_activation=e["arch"]["hidden_activation"], output_activation=e["arch"]["output_activation"],
                        policy_params=e["arch"]["params"])
    else:
        e["artifact"] = dict(object=res["checkpoint"])
    if standin:
        e["banner"] = STANDIN_BANNER
        e["standin_label"] = "stand-in / internal debug only (the operator ruling 04:45Z Dec 3)"
    e["select"] = dict(net_id=nid, skill_id=e["skill_id"], embodiment=e["embodiment"], embodiment_id=e["embodiment_id"],
                       evidence_class=ev, engine=e["engine"], target_engine=e["target_engine"], status=e["status"],
                       claim_status=claim, eligible=eligible, production_selectable=e["production_selectable"],
                       debug_only=standin, kind=e["kind"], row_class=e["row_class"],
                       rate_hz=spec["student"].get("decision_hz", 50) if learned else spec["student"].get("tick_hz", 240),
                       latency_ms=res["latency_ms"], score_0ms=sc.get("score_0ms"), score_20ms=sc.get("score_20ms"),
                       score_nominal_10ms=sc.get("score_nominal_10ms"), params=e["arch"]["params"],
                       in_jane_library=False)
    return e


def _build_tool():
    p = os.path.join(factory_dir(), "tools", "build_nets.py")
    if not os.path.exists(p):
        return None
    sp = importlib.util.spec_from_file_location("_nets_build_tool", p)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def register(spec, res, fdir=None):
    old = os.environ.get("NETS_FACTORY_DIR")
    if fdir:
        os.environ["NETS_FACTORY_DIR"] = fdir
    try:
        return _register(spec, res)
    finally:
        if old is None:
            os.environ.pop("NETS_FACTORY_DIR", None)
        else:
            os.environ["NETS_FACTORY_DIR"] = old


def _register(spec, res):
    errs, _ = validate_spec(spec)
    if errs:
        raise ValueError("spec invalid: " + "; ".join(errs))
    reg = load_registry()
    e = build_entry(spec, res)
    if any(x["net_id"] == e["net_id"] or x["id"] == e["id"] for x in reg["entries"]):
        raise ValueError(f"register: {e['net_id']} already in the registry")
    reg["entries"].append(e)
    tool = _build_tool()
    if tool is not None:
        reg["aggregate"] = dict(reg.get("aggregate") or {}, **tool.aggregates(reg["entries"], reg.get("uncarded_inventory", [])))
    errs = schema_validate(reg, load_schema())
    if errs:
        raise ValueError("registry would be invalid: " + "; ".join(errs[:8]))
    fd = factory_dir()
    os.makedirs(os.path.join(fd, "cards", "nets"), exist_ok=True)
    with open(os.path.join(fd, e["card"]), "w", encoding="utf-8") as f:
        f.write(cardmod.render(e))
    with open(os.path.join(fd, "REGISTRY.json"), "w", encoding="utf-8") as f:
        json.dump(reg, f, indent=1, ensure_ascii=False)
        f.write("\n")
    if tool is not None:
        with open(os.path.join(fd, "REGISTRY.md"), "w", encoding="utf-8") as f:
            f.write(tool.registry_md(reg))
    return e


# ---------------------------------------------------------------- smoke: a deterministic toy factory cycle
def _solve(A, b):
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        for r in range(n):
            if r != c and M[c][c]:
                f = M[r][c] / M[c][c]
                M[r] = [x - f * y for x, y in zip(M[r], M[c])]
    return [M[i][n] / M[i][i] for i in range(n)]


def _episode(rng, w, teacher_mix):
    """Toy 1-D intercept: the ball starts at x0 with speed v; the teacher (privileged) knows x0 + v*T exactly, the
    student sees 3 noisy tracker samples. Returns (visited (obs, teacher label) pairs, credit)."""
    x0, v, T = rng.uniform(-0.2, 0.2), rng.uniform(-0.5, 0.5), 0.6
    obs = [1.0] + [x0 + v * t + rng.gauss(0, 0.002) for t in (0.0, 0.05, 0.1)]
    label = x0 + v * T
    act = label if teacher_mix else sum(a * b for a, b in zip(w, obs))
    return [(obs, label)], 1.0 if abs(act - label) < 0.01 else 0.0


def smoke(out_dir, seed=0):
    spec = scaffold_spec("r0-smoke-intercept", "lab-arm-6dof-blocker", "mujoco", family="toy")
    spec.update(summary="toy 1-D intercept used only by the factory smoke test", debug_only=False)
    spec["teacher"]["description"] = "privileged toy oracle: the exact intercept x0 + v T"
    spec["student"].update(obs_dim=4, hidden=[], act_dim=1)
    spec["recipe"].update(algo="bc+dagger", dyn_commit="none (toy)", seeds=[seed])
    spec["handoff"].update(library_skill="r1-stop", preconditions="toy: ball moving", exit_conditions="toy: episode end")
    errs, _ = validate_spec(spec)
    assert not errs, errs
    tr = random.Random(spec["seeds"]["train_stream"][0] + seed)        # train stream only (Amendment 26)
    data, w, rounds = [], [0.0] * 4, []
    for rnd in range(3):                                               # round 0 = BC, rounds 1-2 = DAgger
        for _ in range(64):
            pairs, _ = _episode(tr, w, teacher_mix=(rnd == 0))
            data += pairs
        A = [[sum(o[i] * o[j] for o, _ in data) + (1e-9 if i == j else 0) for j in range(4)] for i in range(4)]
        b = [sum(o[i] * y for o, y in data) for i in range(4)]
        w = _solve(A, b)
        rounds.append(dict(round=rnd, samples=len(data)))
    ev = random.Random(spec["seeds"]["eval_stream"][0] + seed)         # eval stream, disjoint from the gate
    credit = sum(_episode(ev, w, False)[1] for _ in range(200)) / 200
    ev = random.Random(spec["seeds"]["eval_stream"][0] + seed)
    teacher = sum(_episode(ev, w, True)[1] for _ in range(200)) / 200
    wbytes = json.dumps([round(x, 12) for x in w]).encode()
    run = os.path.join(out_dir, f"r0smoke-s{seed}")
    os.makedirs(run, exist_ok=True)
    with open(os.path.join(run, "policy.json"), "wb") as f:
        f.write(wbytes)
    h = hashlib.sha256(wbytes).hexdigest()
    card = dict(trained=credit, expert=teacher, attempts=200)
    cbytes = json.dumps(card, sort_keys=True).encode()
    with open(os.path.join(run, "card.json"), "wb") as f:
        f.write(cbytes)
    res = dict(net_id=f"r0smoke-s{seed}", name="toy smoke net (never a skill)", claim_status="preliminary",
               checkpoint=dict(path=os.path.join(run, "policy.json"), sha256=h),
               arch=dict(layers=[4, 1], summary="linear 4 -> 1 (toy)"),
               scores=dict(score_0ms=credit, score_20ms=credit, teacher_0ms=teacher, teacher_20ms=teacher),
               judge=dict(cards=[dict(name="smoke", path=os.path.join(run, "card.json"),
                                      sha256=hashlib.sha256(cbytes).hexdigest(),
                                      rows=[["trained", credit], ["expert", teacher], ["attempts", 200]])],
                          audit=dict(status="pass", detail="toy: no contacts"),
                          frames=dict(status="pass", detail="toy: none"),
                          clean_repro=dict(status="pass", detail="re-run below is bit-identical")),
               data=dict(samples=rounds[-1]["samples"], train_wall_s=0.0),
               latency_ms=dict(p50=0.001, p99=0.002, source="toy"),
               recipe=dict(train_command="python3 -m nets.train_skill --smoke --out DIR",
                           command_provenance="the smoke cycle itself"),
               skill_card="cards/r1-arm-stop-learned.md", limits=["toy; never selectable as a real skill"])
    return spec, res, dict(weights_sha256=h, credit=credit, teacher=teacher, rounds=rounds, run_dir=run)


# ---------------------------------------------------------------- list
def list_skills(reg):
    rows = {}
    for e in reg["entries"]:
        r = rows.setdefault(e["skill_id"], dict(learned=0, compiled=0, debug_only=0, classes=set(), selectable=0))
        r["learned" if e["kind"] == "learned_mlp" else "compiled"] += 1
        r["debug_only"] += e["debug_only"]
        r["classes"].add(e["evidence_class"])
        r["selectable"] += e["production_selectable"]
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m nets.train_skill", description=__doc__.split("\n")[0])
    m = ap.add_mutually_exclusive_group(required=True)
    m.add_argument("--list-skills", action="store_true")
    m.add_argument("--scaffold", action="store_true", help="write <out>/<skill>/skill_spec.json")
    m.add_argument("--validate", metavar="SPEC")
    m.add_argument("--dry-run", action="store_true", help="print the exact pipeline commands (runs nothing)")
    m.add_argument("--register", metavar="SPEC", help="add a carded net (needs --result)")
    m.add_argument("--smoke", action="store_true", help="deterministic toy teacher -> BC/DAgger -> card -> registry cycle")
    ap.add_argument("--skill")
    ap.add_argument("--embodiment", choices=sorted(EMBODIMENTS))
    ap.add_argument("--engine", choices=sorted(ENGINES))
    ap.add_argument("--family", help="dyntrain task family for the train command (default r1-trap)")
    ap.add_argument("--spec")
    ap.add_argument("--result")
    ap.add_argument("--out")
    ap.add_argument("--factory-dir", help="registry dir to write (default docs/reference/factory)")
    ap.add_argument("--registry")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.list_skills:
        reg = load_registry(a.registry)
        rows = list_skills(reg)
        if a.json:
            print(json.dumps({k: dict(v, classes=sorted(v["classes"])) for k, v in rows.items()}, indent=1))
            return 0
        print(f"{'skill':28s} learned compiled debug_only production_selectable evidence classes")
        for k, v in sorted(rows.items()):
            print(f"{k:28s} {v['learned']:7d} {v['compiled']:8d} {v['debug_only']:10d} {v['selectable']:21d} "
                  f"{', '.join(sorted(v['classes']))}")
        print("\nplanned library slots (arm-paddle-and-library-plan.md 2.1): " + ", ".join(PLANNED_SKILLS))
        print("embodiments: " + ", ".join(EMBODIMENTS))
        return 0

    def spec_from_args():
        if a.spec:
            return json.load(open(a.spec))
        if not (a.skill and a.embodiment and a.engine):
            ap.error("need --spec, or --skill + --embodiment + --engine")
        return scaffold_spec(a.skill, a.embodiment, a.engine, a.family)

    if a.scaffold:
        if not (a.skill and a.embodiment and a.engine and a.out):
            ap.error("--scaffold needs --skill, --embodiment, --engine and --out")
        spec = scaffold_spec(a.skill, a.embodiment, a.engine, a.family)
        d = os.path.join(a.out, a.skill)
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "skill_spec.json")
        if os.path.exists(p):
            print(f"refusing to overwrite {p}", file=sys.stderr)
            return 1
        with open(p, "w") as f:
            json.dump(spec, f, indent=1)
            f.write("\n")
        with open(os.path.join(d, "README.md"), "w") as f:
            f.write(f"# Skill spec `{a.skill}`\n\nEvidence class `{spec['evidence_class']}`"
                    + (f". **{STANDIN_BANNER}.**" if spec["debug_only"] else ".")
                    + "\n\nFill the TODO fields, then:\n\n```\npython3 -m nets.train_skill --validate skill_spec.json\n"
                      "python3 -m nets.train_skill --dry-run --spec skill_spec.json\n```\n\nSee "
                      "docs/reference/factory/PIPELINE.md.\n")
        errs, warns = validate_spec(spec)
        print(p)
        for x in warns:
            print("warning:", x)
        return 1 if errs else 0

    if a.validate:
        errs, warns = validate_spec(json.load(open(a.validate)))
        if a.json:
            print(json.dumps(dict(ok=not errs, errors=errs, warnings=warns), indent=1))
        else:
            for x in errs:
                print("ERROR:", x)
            for x in warns:
                print("warning:", x)
            print("OK" if not errs else f"{len(errs)} error(s)")
        return 0 if not errs else 1

    if a.dry_run:
        spec = spec_from_args()
        errs, warns = validate_spec(spec)
        if errs:
            for x in errs:
                print("ERROR:", x, file=sys.stderr)
            return 1
        steps = pipeline(spec)
        if a.json:
            print(json.dumps(dict(skill=spec["skill_id"], evidence_class=spec["evidence_class"],
                                  debug_only=spec["debug_only"], warnings=warns,
                                  steps=[dict(stage=s, command=c) for s, c in steps]), indent=1))
        else:
            print(f"# {spec['skill_id']} on {spec['embodiment_id']} / {spec['engine']} -> {spec['evidence_class']}"
                  + (f"  [{STANDIN_BANNER}]" if spec["debug_only"] else ""))
            for x in warns:
                print("# warning:", x)
            for s, c in steps:
                print(f"\n## {s}\n{c}")
        return 0

    if a.register:
        if not a.result:
            ap.error("--register needs --result")
        e = register(json.load(open(a.register)), json.load(open(a.result)), a.factory_dir)
        print(f"registered {e['id']} -> {e['card']}")
        return 0

    if a.smoke:
        import shutil
        import tempfile
        out = a.out or tempfile.mkdtemp(prefix="nets-smoke-")
        spec, res, info = smoke(out)
        _, _, again = smoke(os.path.join(out, "rerun"))
        assert again["weights_sha256"] == info["weights_sha256"], "smoke cycle is not deterministic"
        fd = os.path.join(out, "factory")
        if os.path.exists(fd):
            shutil.rmtree(fd)
        shutil.copytree(a.factory_dir or factory_dir(), fd, ignore=shutil.ignore_patterns("__pycache__"))
        e = register(spec, res, fd)
        ok = e["select"]["production_selectable"] is False and os.path.getsize(os.path.join(fd, e["card"])) > 0
        print(json.dumps(dict(ok=ok, out=out, net_id=e["net_id"], weights_sha256=info["weights_sha256"],
                              credit=info["credit"], teacher=info["teacher"], rounds=info["rounds"],
                              card=os.path.join(fd, e["card"])), indent=1))
        return 0 if ok else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
