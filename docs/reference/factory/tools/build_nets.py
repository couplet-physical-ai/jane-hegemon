#!/usr/bin/env python3
"""FACTORY v1 builder: turn the audited factory registry into the canonical per-net registry and cards.

  python3 docs/reference/factory/tools/build_nets.py [--src /data/jane-hegemon/factory/REGISTRY.json]
      [--out docs/reference/factory] [--no-inventory]

Chain: tools/build_registry.py (reads every card / result / manifest file on disk, measures the bench) writes the
34 verified entries; this script adds, per net: net id, card path, evidence class (renamed LAB_ARM_PHYSX_960 ->
LAB_ARM_PHYSX_960HZ), debug_only, claim status, the exact train command (verbatim from the doc, or rebuilt from the
run's manifest.json argparse namespace, labelled which), samples and recorded wall clock (read from manifest.json /
es_curve.csv / eval.json), audit / frames / clean re-run status, limits and handoff metadata. It then renders
REGISTRY.json, REGISTRY.md, SOURCES.md, cards/nets/<net-id>.md and the per-net link block of each skill card.

Runs on the devbox (it reads /data/jane-hegemon). Standard library only. Deterministic: same inputs, same bytes.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
sys.path.insert(0, REPO)
from nets import cards as cardmod  # noqa: E402
from nets._registry import STANDIN_BANNER  # noqa: E402

JH = "/data/jane-hegemon"
DOC = JH + "/research/L13/dynamics"
LEGACY = {"LAB_ARM_PHYSX_960": "LAB_ARM_PHYSX_960HZ"}
BUILT_UTC = "2026-12-03T12:30Z"


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fref(p, note=None):
    d = {"path": p, "exists": os.path.exists(p)}
    if d["exists"]:
        d["sha256"] = sha256(p)
    if note:
        d["note"] = note
    return d


def jload(p):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def slug_of(impl):
    s = impl[len("learned-"):] if impl.startswith("learned-") else impl
    return s.replace("@", "-")


def family_of(slug):
    for pre in ("rust-oracle", "fr-dyn", "rust-trap", "rust-cupcatch", "r1l13", "r2arm", "r2a17", "r2cpu",
                "paddle2-slow", "midv3", "fastv3", "keepup", "wallta", "wallbadw"):
        if slug.startswith(pre):
            return pre
    raise SystemExit(f"unknown family for {slug}")


def seed_of(slug):
    m = re.search(r"-s(\d)$", slug)
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- train commands
def argv_from_ns(ns, skip=()):
    out = []
    for k, v in ns.items():
        if k in skip or v is None:
            continue
        if isinstance(v, bool):
            if v:
                out.append(f"--{k}")
            continue
        if v == "" and k in ("init_from", "recard", "recard_tag"):
            continue
        out.append(f"--{k} {v}")
    return " ".join(out)


R1L13_CMD = ("cd <git worktree of dyn ec386e8>/train && env DYN_R1_BAND=l13 DYN_TOOL_CLEAR=0.005 DYN_TOOL_LIFT=0.02 "
             "DYN_TOOL_FORCE_JUDGE=69 DYN_TOOL_TABLE_FAILS=0 DYN_TOOL_FORCE_PEN=0.002 DYN_ARM_IK=lm "
             "DYN_ARM_IK_WE=10 DYN_ARM_REF=ramp DYN_ARM_IK_WZ=5 timeout 7200 python train_ppo.py --family r1-trap "
             "--algo es --device cpu --backend arm --n 256 --threads 2 --hidden 256,256 --seed {s} --bc_steps 102400 "
             "--dagger_rounds 6 --es_P 16 --es_R 8 --es_sigma 0.005 --es_lr 0.001 --minutes 20 --history 24 "
             "--est_window 0.3 --act_delay 0,0.02 --eval_attempts 640 --eval_n 256 --eval_latencies 0,0.02 "
             "--name r1l13-s{s}")
WALLTA_CMD = ("cd <git worktree of dyn 6ee4709>/train && DYN_WALL_TRAVEL_ACT=0.02 timeout 7200 python "
              "tools/train_wall.py --seed {s} --huber 1.0 --name wallta-s{s} --labels trained,expert,zero")
WALLBADW_CMD = ("cd <git worktree of dyn 503e1e1>/train && DYN_WALL_PACE=slowbad DYN_WALL_TRAVEL_ACT=0.02 timeout 7200 "
                "python tools/train_wall.py --seed {s} --huber 1.0 --rounds 8 --bad_w 4 --name wallbadw-s{s} "
                "--labels trained,expert,zero")
PADDLE3_CMD = ("cd <git worktree of dyn d238564>/train && DYN_PADDLE_PACE={pace} DYN_PADDLE_HIST=24 DYN_PADDLE_ACCFIT=1 "
               "timeout 7200 python tools/train_paddle.py --seed {s} --rounds {rounds} --name {pace}v3-s{s}")
REFLEX_BUILD = ("cd <git worktree of dyn-reflex jh-l13-dyn-reflex @ 3231bb0>/runtime && timeout 3600 cargo zigbuild "
                "--release --offline   # crate crates/jl-dyn-reflexes, floor toolchain rust-989d3b5662b6, x86_64 glibc 2.28")


def recipe_for(fam, slug, s, e, man):
    doc_tl = f"{DOC}/training-loop.md"
    if fam == "r1l13":
        return dict(algo="BC + DAgger 6 rounds from the privileged scripted expert, then 20 min ES (16 antithetic pairs "
                         "x 8 envs, sigma 0.005, Adam lr 0.001), force judge in the reward",
                    commit="dyn ec386e8", doc=f"{DOC}/arm-stop-L13.md section 4",
                    command_provenance="verbatim from arm-stop-L13.md section 4 (seed substituted); argv matches the "
                                       "run's manifest.json `es` namespace",
                    train_command=R1L13_CMD.format(s=s))
    if fam in ("r2arm", "r2a17", "r2cpu"):
        ns = dict(man["es"])
        argv = argv_from_ns(ns)
        commit = {"r2a17": "dyn 4e1a457"}.get(fam)
        env = ""
        prov = "argv rebuilt exactly from the run's manifest.json `es` block (train_ppo.py's argparse namespace)"
        if fam == "r2a17":
            env = "DYN_LAB_SCENE=<lab scene.xml> DYN_ARM_IK=lm DYN_ARM_IK_WE=10 DYN_ARM_REF=ramp "
            prov += "; env switches from the training-loop.md 7.11.3 re-run line (manifest.json does not record env)"
        elif fam == "r2arm":
            prov += "; env switches are not recorded in manifest.json (R2 arm switches: training-loop.md 7.10.2 / 7.10.2b)"
        else:
            prov += "; no env switches (stand-in CPU world)"
        wt = f"<git worktree of {commit}>" if commit else "<dyn worktree at the training commit (not recorded in the run dir)>"
        algo = ("ES warm-started from runs/r2arm-catch-s0 (DAgger + 12 min ES), +40 min ES"
                if slug == "r2arm2-catch-s0" else
                f"BC + DAgger {ns.get('dagger_rounds')} rounds from the privileged scripted expert, then "
                f"{ns.get('minutes'):g} min ES; action latency U[0, 20] ms")
        return dict(algo=algo, commit=commit, doc=doc_tl + {"r2arm": " 7.10.2 / 7.10.2b", "r2a17": " 7.11.3",
                                                            "r2cpu": " 7.9.2"}[fam],
                    command_provenance=prov,
                    train_command=f"cd {wt}/train && {env}timeout 7200 python train_ppo.py {argv}")
    if fam == "paddle2-slow":
        return dict(algo="BC + DAgger 4 rounds from the privileged scripted expert, then 20 min ES",
                    commit="dyn 6fbe9bf / 8d3c04a", doc=doc_tl + " 7.10.5 / 7.10.5b",
                    command_provenance="argv rebuilt exactly from the run's manifest.json `args`; pace via "
                                       "DYN_PADDLE_PACE=slow (the env default)",
                    train_command="cd <git worktree of dyn 8d3c04a>/train && DYN_PADDLE_PACE=slow timeout 7200 python "
                                  "tools/train_paddle.py " + argv_from_ns(man["args"]))
    if fam in ("midv3", "fastv3"):
        pace, rounds = ("mid", 8) if fam == "midv3" else ("fast", 12)
        return dict(algo=f"BC + DAgger {rounds} rounds from the privileged scripted expert; 20 min ES was run and "
                         "LOWERED every seed, so the shipped weights are the DAgger warm start (warm_start.pt)",
                    commit="dyn d238564", doc=doc_tl + " 7.11.2",
                    command_provenance="RECONSTRUCTED: no manifest.json in the run dir; env switches and round count "
                                       "from training-loop.md 7.11.2, other flags at train_paddle.py defaults "
                                       "(not verified against the run)",
                    train_command=PADDLE3_CMD.format(pace=pace, s=s, rounds=rounds))
    if fam == "keepup":
        return dict(algo="BC + DAgger 4 rounds of 409,600 states from the privileged scripted expert, then 20 min ES",
                    commit="dyn e491474", doc=doc_tl + " 7.11.1",
                    command_provenance="argv rebuilt exactly from the run's manifest.json `args` (env_switches {})",
                    train_command="cd <git worktree of dyn e491474>/train && timeout 7200 python tools/train_keepup.py "
                                  + argv_from_ns(man["args"], skip=("audit_only",)))
    if fam == "wallta":
        if man:
            env = " ".join(f"{k}={v}" for k, v in man.get("env_switches", {}).items())
            cmd = (f"cd <git worktree of dyn 6ee4709>/train && {env} timeout 7200 python tools/train_wall.py "
                   + argv_from_ns(man["args"], skip=("audit_only",)))
            prov = "argv rebuilt exactly from the run's manifest.json `args` + `env_switches`"
        else:
            cmd, prov = WALLTA_CMD.format(s=s), "verbatim from training-loop.md 7.13.2 'Training command' (seed substituted)"
        return dict(algo="DAgger 7 rounds (0-6) of 409,600 states from the hand-written expert, Huber 1.0 fit, no ES; "
                         "travel clip in the action interface", commit="dyn 6ee4709", doc=doc_tl + " 7.13.2",
                    command_provenance=prov, train_command=cmd)
    if fam == "wallbadw":
        return dict(algo="DAgger 8 rounds from the hand-written expert, Huber 1.0, perturbed-rebound states weighted 4x "
                         "(--bad_w 4), no ES", commit="dyn 503e1e1", doc=doc_tl + " 7.15.2",
                    command_provenance="verbatim from training-loop.md 7.15.2 (seed substituted)",
                    train_command=WALLBADW_CMD.format(s=s))
    # compiled reflexes: no training; the build line
    if fam == "rust-oracle":
        return dict(algo="none (hand-written privileged planner, tuned on non-gate dev seeds only, Amendment 26)",
                    commit="dyn-reflex 3231bb0 + oracle patch", doc=f"{DOC}/r1-exam.md section 4",
                    command_provenance="no training; build line not recorded in the factory sources (object built from "
                                       "dyn-reflex 3231bb0 + scratch/jh-l13-dyn-oracle/oracle.patch)",
                    train_command="# no training run. Build: dyn-reflex 3231bb0 + oracle.patch, crate jl-dyn-reflexes "
                                  "(build line not recorded)")
    return dict(algo="none (hand-written compiled planner: FK, IK, clearance, joint-range and inverse-dynamics checks)",
                commit="dyn-reflex 3231bb0", doc=f"{DOC}/reflexes.md 0a",
                command_provenance="no training; build line from the card text (bit-identical rebuild of the x86_64 "
                                   "object from a clean worktree)", train_command="# no training run. Build:\n" + REFLEX_BUILD)


# ---------------------------------------------------------------- samples and wall clock
def data_for(fam, slug, e, man, run_dir):
    samples, ssrc, wall, wsrc = None, "not recorded in the run dir", None, "not recorded in the run dir"
    parts = []
    if man and (man.get("warm_start") or {}).get("rounds"):
        samples = man["warm_start"]["rounds"][-1]["samples"]
        ssrc = "manifest.json warm_start.rounds[-1].samples"
    ev = jload(os.path.join(run_dir, "eval.json")) or {}
    if isinstance(ev.get("dagger"), list) and ev["dagger"]:
        samples = ev["dagger"][-1]["samples"]
        ssrc = "eval.json dagger[-1].samples"
        dw = [r.get("wall_s") for r in ev["dagger"]]
        if all(isinstance(x, (int, float)) for x in dw):
            parts.append(("DAgger", float(sum(dw)), "eval.json dagger[*].wall_s"))
    if slug == "r2arm2-catch-s0":
        ssrc = "none of its own: ES warm-started from runs/r2arm-catch-s0 (--init_from, --bc_steps 0)"
    if samples is None and fam in ("wallta", "wallbadw", "midv3", "fastv3"):
        per = {"wallta": (409600, 7), "wallbadw": (409600, 8), "midv3": (102400, 8), "fastv3": (102400, 12)}[fam]
        ssrc = (f"not recorded in the run dir; by recipe {per[1]} rounds x {per[0]:,} = {per[0] * per[1]:,} "
                "(not counted from the run)")
    esw = None
    if man and isinstance(man.get("es_wall_s"), (int, float)):
        esw, esrc = float(man["es_wall_s"]), "manifest.json es_wall_s"
    else:
        p = os.path.join(run_dir, "es_curve.csv")
        if os.path.exists(p):
            rows = list(csv.DictReader(open(p)))
            if rows and rows[-1].get("wall_s"):
                esw, esrc = float(rows[-1]["wall_s"]), "es_curve.csv last row wall_s"
    if esw is not None:
        parts.append(("ES", esw, esrc))
    if parts:
        wall = round(sum(p[1] for p in parts), 1)
        wsrc = " + ".join(f"{n} {v:g} s ({src})" for n, v, src in parts)
        if not any(n == "DAgger" for n, _, _ in parts) and fam not in ("rust-oracle",):
            wsrc += "; DAgger / BC wall time not recorded, so this is a lower bound"
    return dict(samples=samples, samples_source=ssrc, train_wall_s=wall, wall_clock_source=wsrc)


# ---------------------------------------------------------------- per-family knowledge (from the skill cards / docs)
GRIPPER_IO = dict(
    inputs="ABI v1 obs[136] f64: time, q / dq / tau for 6 joints, gripper, wrist F/T, cue[8], up to 16 tracker samples "
           "(capture time, arrival time, xyz, sigma) (research/L13/dynamics/runtime.md, P-3)",
    outputs="ABI v1 cmd[20] f64: q, dq, tau_ff for 6 joints plus gripper q / tau, into the unchanged MIT servo law; "
            "status 0 = new command, 1 = hold, < 0 = error; a missed tick holds the last command",
    action_interface="planner constraints in the controls layer only (FK, IK, clearance, joint reference ranges, "
                     "inverse-dynamics torque check); nothing is clamped in the model, the simulator or the lab server (D103)")
STAGE_PADDLE_AI = ("stage x / y / z offset setpoints and paddle pitch / yaw setpoints to the stage position servos and "
                   "the attitude servos (first order, 40 ms); any travel clip lives in the controls layer, never in the "
                   "model or the simulator (D103)")
EXPERT_PRIV = ("privileged scripted expert (reads the launcher / true ball state that the student never sees); the "
               "student observes only the noisy, delayed nominal tracker and its own state (DAgger labels at the "
               "student's visited states)")

HANDOFF = {
    "r1-arm-stop": dict(library_skill="r1-stop",
                        preconditions="ball on the table (z about r_ball), horizontal motion toward the band",
                        exit_conditions="ball stopped (|v| < 0.02 m/s for 1 s) or exited the workspace"),
    "r2-arm-cup-catch": dict(library_skill="r2-catch",
                             preconditions="airborne ball (z > 0.06 m) on a downward / incoming arc into reach",
                             exit_conditions="ball captured and settled in the cup, or missed"),
    "r2-standin-cup-catch": dict(library_skill="r2-catch (stand-in stage)",
                                 preconditions="airborne ball on an incoming arc over the stage's travel box",
                                 exit_conditions="ball still in the cup for 1 s, or missed"),
    "r4-standin-paddle-target": dict(library_skill="r4-hit (stand-in stage)",
                                     preconditions="airborne ball approaching the strike plane, target ring cue set",
                                     exit_conditions="post-impact ball moving away from the paddle"),
    "r5-standin-keepup": dict(library_skill="r5-keepup (stand-in stage)",
                              preconditions="ball cycling vertically above the paddle",
                              exit_conditions="apex lost or lateral excursion out of the keep-up zone -> recover"),
    "r6a-standin-wall-rally": dict(library_skill="r6a-rally (stand-in stage)",
                                   preconditions="ball rebounding from the wall into the strike zone",
                                   exit_conditions="perturbed bad rebound or edge reach -> recover; cap of 20 returns"),
}

SKILL_SUMMARY = {
    "r1-arm-stop": "Bring the tool into a rolling ball's path, give way on contact, hold the ball at rest inside the "
                   "band for 1 s within the 4 s attempt.",
    "r2-arm-cup-catch": "Move a cup under a tossed ball, give way on impact, keep the ball in the cup until it is "
                        "still for 1 s.",
    "r2-standin-cup-catch": "Stand-in stage carrying a cup catches a tossed foam ball and keeps it still for 1 s.",
    "r4-standin-paddle-target": "One bat of a tossed table-tennis ball onto a goal-conditioned floor target ring "
                                "(credit 1 inside 0.15 m, 0.5 inside 0.30 m).",
    "r5-standin-keepup": "Bounce a table-tennis ball on the paddle again and again, cap 20 legal bounces "
                         "(credit log(1 + min(L, 20)) / log(21)).",
    "r6a-standin-wall-rally": "Return a table-tennis ball against a wall into the legal area again and again, cap 20 "
                              "returns (credit log(1 + min(L, 20)) / log(21)).",
}

SKILL_CARD = {"r1-arm-stop/compiled": "cards/r1-arm-stop-physx-reflexes.md", "r1-arm-stop/learned": "cards/r1-arm-stop-learned.md",
              "r2-arm-cup-catch": "cards/r2-arm-cup-catch.md", "r2-standin-cup-catch": "cards/r2-standin-cup-catch.md",
              "r4-standin-paddle-target": "cards/r4-paddle-target-standin.md",
              "r5-standin-keepup": "cards/r5-keepup-standin.md", "r6a-standin-wall-rally": "cards/r6a-wall-rally-standin.md"}

BOX = "/data/jane-hegemon/scratch/jh-l13-dynexam/box"

FAM = {
    "rust-oracle": dict(
        embodiment_id="lab-arm-6dof-gripper", engine="physx-960", claim="reference-only",
        claim_note="privileged reference; its gate numbers meet the G-D5 bar but no acceptance line was found on disk",
        stage="lab server PhysX world at 960 Hz, lab line lab-l13 @ 9ddb6bf, task package T1350 (package sha256 "
              "29569164...ba83), left arm with the closed gripper, 28 mm 26 g stone ball, reset tier recreate",
        io=GRIPPER_IO, teacher="none: it IS the privileged reference (exact ball state and exact rolling deceleration; "
                               "an exact 240 Hz tracker). It is the teacher-class line the learned students are measured against.",
        audit=("pass", f"35 body pairs, {BOX}/audit_oracle_c1.json and audit_oracle_gen.json: every arm / hand / finger "
                       "pair vs table, floor, arm 0.0 mm; the script's '0 clean' comes from the by-design 6.12 mm "
                       "finger-finger hull pair and the listed zero-pose link5-hand overlap"),
        frames=("not on disk", "no frame sheet for the oracle runs; per-tick arm states in box/x_oracle_c1_*/arm/*.npz; "
                               "16 HD PhysX 960 Hz plates replayed from its audited trajectories (PLATES-MANIFEST.md)"),
        repro=("not on disk", "no clean re-run record found in the factory sources"),
        limits=["Privileged: never a deployable skill, never shown to Jane.",
                "Sits at the task's geometric cap: no straight-line stop can score above 0.7812 nominal (5 of 40 "
                "nominal paths never enter the band; prereg Amendment 25).",
                "Weak at 0 ms on fresh seeds (0.4938 vs 0.8688 nominal).",
                "Worst tick 3.0 ms exceeds the 2.08 ms budget; 2 overruns in 119,971 ticks."]),
    "fr-dyn": dict(
        embodiment_id="lab-arm-6dof-gripper", engine="physx-960", claim="accepted",
        claim_note="frozen classical baseline for the dynamics gates (G-D6 PASS); never in Jane's library (P-6)",
        stage=None, io=GRIPPER_IO,
        teacher="none: frozen classical baseline (the rust:trap@0.4 object with modest settings: tracker only, "
                "gravity-only fit, 0.1 s window, rigid stop, fixed 10 ms offset).",
        audit=("pass", f"{BOX}/audit_frdyn.json: 35 pairs, arm / hand / finger vs table, floor, arm 0.0 mm"),
        frames=("pass", f"{BOX}/frames_frdyn0.png"),
        repro=("not on disk", "no clean re-run record found in the factory sources"),
        limits=["Baseline only: 0.4062 nominal; exists to set the G-D5 bar (FR-dyn + 0.15).",
                "Every failed attempt fails the task rule only, never a safety rule."]),
    "rust-trap": dict(
        embodiment_id="lab-arm-6dof-gripper", engine="physx-960", claim="accepted",
        claim_note="xeng5 PhysX vs MuJoCo PASS (xeng.md 10.1); T1350 gate card is report only; not in Jane's library",
        stage=None, io=GRIPPER_IO,
        teacher="none: hand-written tracker-only compiled stop reflex (three contact faces, every pose inside the "
                "joint reference ranges).",
        audit=("pass", f"{BOX}/audit_trap04.json: 35 pairs, arm / hand / finger vs table, floor, arm 0.0 mm; xeng5 "
                       "0 strikes, 0 self, 0 force fails"),
        frames=("pass", f"{BOX}/frames_trap0.png, scratch/jh-l13-dyn/xeng5/frames/physx960_trap04.png, "
                        "scratch/jh-l13-dyn/reflex3/frames/trap_lat10_r3.png"),
        repro=("pass", "object rebuilt bit-identical from the clean worktree (reflex3/wt-repro); PhysX re-run per "
                       "xeng.md 10.3"),
        limits=["0 ms scores 0.3187, below 10 ms and 20 ms; cause not diagnosed on disk.",
                "PhysX ball impact peaks are about 10x lower than MuJoCo's stiff contact (xeng.md 10.1).",
                "Its own config calls it 'a candidate STAND-IN for the gates only ... never scored' (trap04.json)."]),
    "rust-cupcatch": dict(
        embodiment_id="lab-arm-6dof-democup", engine="mujoco", claim="accepted",
        claim_note="accepted by Hegemon 12:03Z Dec 2 (reflexes.md 0a), MuJoCo only: the cup pair is not possible in "
                   "PhysX yet (BOARD.md 13:46Z Dec 2)",
        stage="dyn MuJoCo test bed, lab arm MJCF (demo scene jldyn/demo_a6c8c0e), self-collision on, physics 4.8 kHz, "
              "480 Hz ticks in deadline mode, nominal tracker 200 Hz / 20 ms / 2 mm",
        io=GRIPPER_IO, teacher="none: hand-written compiled cup catch (incremental catch-point search, per-plan torque "
                               "check, latency-aware command for t + L, poses inside the joint reference ranges).",
        audit=("pass", "dyn/audit/contact_audit.py @ 33235c0, 45 body pairs, every physics step: no no-contact arm pair "
                       "> 1 mm except the excluded finger-finger pair; arm / hand / cup vs table 0 attempts within 1 mm; "
                       "sustained ball force <= 26.5 N (judged at 69 N) (reflexes.md 0a)"),
        frames=("pass", "scratch/jh-l13-dyn/reflex3/frames/lob_lat10_r3.png, hard_lat10_r3.png"),
        repro=("pass", "clean worktree of 3231bb0: lob 74 (card 75, one seed differs), hard 14 (card 15)"),
        limits=["No PhysX card.", "Hard toss is weak (15-17 / 100): the torque check from arm-clear poses, not the "
                                  "joint range.", "75 / 100 on the lob toss with the demo cup at 10 ms."]),
    "r1l13": dict(
        embodiment_id="lab-arm-6dof-blocker", engine="mujoco", claim="awaiting-physx",
        claim_note="carded with contact audit, frames and a clean re-run in MuJoCo; PhysX 960 Hz transfer (A5) in flight",
        stage="lab arm MJCF as dyn/demo/scene.py lifts it, recorded position servos kp 40/65/65/25/12/12, gravity "
              "compensation; MuJoCo CPU 2 kHz, 40 sub-steps per 50 Hz decision; tracker 200 Hz / 20 ms / 2 mm / 1 % drops; "
              "L13 band x 0.20-0.40 m, |y| <= 0.14 m",
        io=dict(inputs=None, outputs=None,
                action_interface="Levenberg-Marquardt IK (DYN_ARM_IK=lm, WE=10, WZ=5 height weight), targets ramped over "
                                 "the decision, to the recorded position servos; tool lift 0.02 m; the 69 N press, link "
                                 "strike, self-contact and joint ranges are judged, never enforced (D103)"),
        teacher=EXPERT_PRIV + " Teacher: the scripted rolling-ball stop expert (privileged launcher state). Reward "
                "for the ES stage: task credit with the 69 N force judge (DYN_TOOL_FORCE_PEN=0.002 per N).",
        audit=("pass", "tools/arm_audit.py, every body pair every 2 ms, 128 attempts per seed: no no-contact pair > 1 mm; "
                       "deepest enabled pair 0.3 mm; arm links on table / floor 0.0 mm (arm-stop-L13.md 4)"),
        frames=("pass", "aud_trained/frames_trained.png in the run dir; 3 successes and 2 failures looked at by "
                        "jh-l13-dyn-train9"),
        repro=("pass", "devbox clean worktree of ec386e8: every judged field of the learned rows equal at both latencies"),
        limits=["Below the privileged scripted expert on 3 of 3 seeds (not a learned win).",
                "MuJoCo only: no PhysX card and no lab-hook (ABI v1) export of this checkpoint yet.",
                "Tool is a hand-mounted stand-in blocker, not the closed gripper the PhysX reflex cell uses.",
                "Failure modes: ball reaches the blocker but is not at rest 1 s before the clock ends; band-end placement; "
                "travel-phase presses above 69 N at far reach.",
                "Do-nothing is not exactly zero (up to 0.003): slow balls can come to rest in the band."]),
    "r2arm": dict(
        embodiment_id="lab-arm-6dof-r2cup-bracket", engine="mujoco", claim="preliminary",
        claim_note="carded in MuJoCo but too weak to deploy (credit 0.23-0.30); trained under the old excludes and "
                   "re-carded, not retrained, in the Amendment 17 self-collision world",
        stage="dyntrain/armr2env.py: lab arm MJCF with the trainer's R2 cup on a 90 deg hand bracket; MuJoCo CPU 2 kHz, "
              "50 Hz decisions, nominal tracker",
        io=dict(inputs=None, outputs=None,
                action_interface="LM IK (cup axis vertical) to ramped joint targets for the recorded position servos; "
                                 "torque ceilings reported, not enforced (D103)"),
        teacher=EXPERT_PRIV + " Teacher: the scripted cup-catch expert, weak on this arm (0.15-0.20: the stock servos "
                "track the cup target 20-50 mm late). ES reward: catch credit.",
        audit=("pass", "BOARD.md 07:19Z / 07:39Z Dec 2, actuator-1/audit-r2arm2-catch-s0/audit_trained.json (128 attempts): "
                       "cup-table, cup-floor, arm-table / floor 0.0 mm, arm self contact 0; joint-range re-judge "
                       "(BOARD.md 10:23Z): no joint reached its range"),
        frames=None, repro=("not on disk", "no clean re-run record for this checkpoint"),
        limits=["Weak catch (credit 0.23-0.30): above the weak scripted expert, not a usable catch.",
                "No PhysX card for any cup catch.",
                "Trained under the old excludes; re-carded with self-collision on, not retrained."]),
    "r2a17": dict(
        embodiment_id="lab-arm-6dof-r2cup-bracket", engine="mujoco", claim="preliminary",
        claim_note="retrained in the Amendment 17 self-collision world; credit 0.23-0.29, too weak to deploy",
        stage="dyntrain/armr2env.py at dyn 4e1a457, Amendment 17 self-collision world on by default; MuJoCo CPU 2 kHz",
        io=dict(inputs="137 = tracker history 24 x (x, y, z, age, delivered) + cup position 3 + cup velocity 3 + previous "
                       "action 3 + 1 + LS ball estimate 7",
                outputs="3 = cup target offset from home in x / y / z (low-pass)",
                action_interface="LM IK (cup axis vertical) to ramped joint targets for the recorded position servos; "
                                 "the Amendment 17 judge also sits in the training reward (DYN_ARM_FAILREWARD=1)"),
        teacher=EXPERT_PRIV + " Teacher: the scripted cup-catch expert (weak on this arm). Reward: catch credit with "
                "the Amendment 17 judge (a failed attempt loses its win bonus and takes -2).",
        audit=None, frames=None, repro=None,
        limits=["Weak catch (credit 0.23-0.29): above the weak scripted expert, not a usable catch.", "No PhysX card.",
                "Torque against the recorded ceilings is reported per attempt in eval_latency.json, never enforced (D103)."]),
    "r2cpu": dict(
        embodiment_id="standin-3axis-cup", engine="mujoco", claim="debug-only",
        stage="stand-in 3-axis Cartesian stage carrying a cup (three slide joints, 0.25 kg per carriage, kp 400 N/m, "
              "kv 40 N s/m), MuJoCo CPU 2 kHz; per-tick runtime 4.8 kHz physics, 480 Hz deadline ticks, 50 Hz decisions",
        io=dict(inputs="137 = delivered tracker history 24 x (x, y, z, age, delivered) + LS ball estimate 7 + stage state "
                       "+ previous action 3; never the true ball state",
                outputs="3 = cup target offset from home (low-pass); decides at the first tick at or after each 20 ms mark",
                action_interface="stage position servos; no torque ceiling applies to a stand-in stage (D103: nothing "
                                 "bounded in the model)"),
        teacher=EXPERT_PRIV + " Teacher: the scripted stage cup-catch expert. ES reward: catch credit.",
        audit=("pass (stand-in)", "'stand-in R2 cup 84 / 81 / 77 STANDS' (BOARD.md 07:39Z Dec 2, contact-audit.md); "
                                  "cup never within 191 mm of the table"),
        frames=None, repro=None,
        limits=["Stand-in stage, not the lab arm.", "Slow foam ball (release 3-4.8 m/s, flight 0.6-0.9 s).",
                "Uncalibrated contact values.", "Failure modes: rim hits, bounce-outs, not yet still at the end."]),
    "paddle2-slow": dict(
        embodiment_id="standin-3axis-paddle", engine="mujoco", claim="debug-only",
        stage="stand-in 3-axis stage + mounted 75 mm paddle disc, fixed world (paddle-table contact on, a touch fails); "
              "MuJoCo CPU 2 kHz, 50 Hz decisions; ball-paddle impacts by the calibrated event bounce law (G3 open); "
              "SLOW pace (flight 0.55-0.80 s, spin 0-20 rad/s)",
        io=dict(inputs="74 = tracker history 10 x 5 + launcher / ball-fit features, paddle state, previous action 5, "
                       "target ring, flags (dyntrain/paddleenv.py obs_dim)",
                outputs="5 = stage x / y / z offset setpoints + paddle pitch / yaw setpoints",
                action_interface=STAGE_PADDLE_AI),
        teacher=EXPERT_PRIV + " Teacher: the scripted paddle-to-target expert. ES reward: ring credit.",
        audit=("pass (stand-in)", "eval.json audit block: paddle-table / -floor 0 attempts over 1 mm; table touches "
                                  "counted as fails (s0: 3.1 % / 4.3 %)"),
        frames=("pass (stand-in)", "scratch/jh-l13-dyn/train4/rec/frames_slow_success.png"),
        repro=None,
        limits=["Stand-in stage, not the lab arm.", "Easy tier: learned roughly equals the expert (not a learned win).",
                "Event-law impacts, not a contact simulation."]),
    "midv3": dict(
        embodiment_id="standin-3axis-paddle", engine="mujoco", claim="debug-only",
        stage="stand-in 3-axis stage + mounted paddle, fixed world; MID pace (flight 0.35-0.50 s, spin 0-60 rad/s); "
              "event bounce law (G3 open); DYN_PADDLE_HIST=24 DYN_PADDLE_ACCFIT=1",
        io=dict(inputs="153 = 24-sample tracker history x 5 + a 9-number free-acceleration LS fit + paddle state + "
                       "previous action 5 + target ring + flags", outputs="5 = stage x / y / z + pitch / yaw setpoints",
                action_interface=STAGE_PADDLE_AI),
        teacher=EXPERT_PRIV + " Teacher: the scripted paddle-to-target expert (0.974-0.979 at mid).",
        audit=("pass (stand-in)", "paddle-table / -floor 0 attempts over 1 mm in all rows; rim crossings 0 of 1,280; "
                                  "second engine 78-94 % of impacts within 1 deg"),
        frames=("pass (stand-in)", "scratch/jh-l13-dyn/train5/rec/frames_midv3_s1.png (s1 recorded)"),
        repro=("pass", "clean worktree of dyn 5ae909b: --recard --weights warm_start.pt reproduces the cards exactly"),
        limits=["Stand-in stage, not the lab arm.", "Below the privileged expert (0.851-0.973 vs 0.974-0.979).",
                "Shipped weights are the DAgger warm start; ES lowered every seed."]),
    "fastv3": dict(
        embodiment_id="standin-3axis-paddle", engine="mujoco", claim="debug-only",
        stage="stand-in 3-axis stage + mounted paddle, fixed world; FAST pace (flight 0.16-0.24 s, spin 0-150 rad/s); "
              "event bounce law (G3 open); DYN_PADDLE_HIST=24 DYN_PADDLE_ACCFIT=1",
        io=dict(inputs="153 (as midv3)", outputs="5 = stage x / y / z + pitch / yaw setpoints",
                action_interface=STAGE_PADDLE_AI),
        teacher=EXPERT_PRIV + " Teacher: the scripted paddle-to-target expert (0.998-1.000 at fast).",
        audit=("pass (stand-in)", "paddle-table / -floor 0 attempts over 1 mm; rim crossings 0 of 1,280; second engine "
                                  "only 44-50 % of impacts within 1 deg (max 3.2 deg): event-law physics only"),
        frames=("pass (stand-in)", "scratch/jh-l13-dyn/train5/rec/frames_fastv3_s2.png (s2 recorded)"),
        repro=("pass", "clean worktree of dyn 5ae909b: DYN_PADDLE_PACE=fast --recard reproduces the cards exactly"),
        limits=["Stand-in stage, not the lab arm.", "Well below the privileged expert (0.77-0.88 vs 0.998-1.000).",
                "The second engine disagrees by more than 1 deg on about half the impacts."]),
    "keepup": dict(
        embodiment_id="standin-3axis-paddle", engine="mujoco", claim="debug-only",
        stage="stand-in 3-axis stage + mounted paddle, fixed paddle world (dyntrain/keepupenv.py, dyn e491474); MuJoCo "
              "CPU 2 kHz; event bounce law (G3 open); SLOW tier",
        io=dict(inputs="102 = tracker history 16 x 5 + 22 (ball fit, paddle state, previous action 5, bounce counters; "
                       "keepupenv.py obs_dim = H*5 + 22)", outputs="5 = stage x / y / z + pitch / yaw setpoints",
                action_interface=STAGE_PADDLE_AI),
        teacher=EXPERT_PRIV + " Teacher: the scripted keep-up expert (1.000 at the cap).",
        audit=("pass (stand-in)", "paddle-table / -floor 0 touches in every row; ball at the judged landing <= 1.9 mm; "
                                  "rim crossings 0; second engine s0 100 % within 1 deg"),
        frames=("pass (stand-in)", "scratch/jh-l13-dyn/train5/rec/frames_keepup_s2.png"),
        repro=("pass", "clean worktree of dyn e491474, 256 attempts: s0 1.000 / 1.000, s1 1.000 / 1.000, s2 0.995 / 0.989"),
        limits=["Stand-in stage, not the lab arm.", "Saturated: learned = expert at the 20-bounce cap (no learned win).",
                "s2 loses 14 of 20 lost balls to the table."]),
    "wallta": dict(
        embodiment_id="standin-3axis-paddle", engine="mujoco", claim="debug-only",
        stage="stand-in 3-axis stage + mounted 75 mm paddle, wall 1.5-2.0 m; SLOW tier (serve 3.6-4.5 m/s); MuJoCo CPU "
              "2 kHz; paddle impacts by the event bounce law (G3 open), wall bounce on working coefficients (G-WALL open)",
        io=dict(inputs="143 = tracker history 24 x (x, y, z rel. paddle rest, 10 x age, delivered) + gravity LS fit 3 + 3 "
                       "+ fit count 1 + paddle centre 3 + velocity 3 + tilt 2 + previous action 5 + wall offset 1 + "
                       "heading flag 1 + returns / 20",
                outputs="5 = stage x / y / z offset setpoints (x 0.35 m) + pitch / yaw setpoints (x 0.9 rad)",
                action_interface="the controls layer clips the commanded stage offset 2 cm inside the drawn travel box "
                                 "(DYN_WALL_TRAVEL_ACT=0.02); nothing bounded in the model or the simulator (D103)"),
        teacher="hand-written wall-rally expert in the same (travel-clipped) interface; DAgger labels at the student's "
                "visited states. No reward stage (no ES).",
        audit=("pass (stand-in)", "every attempt to its end: paddle-table / -floor / -wall 0 every row; hits outside the "
                                  "travel box 0 of about 8,400-8,500; rim crossings counted as faults"),
        frames=None,
        repro=("pass", "DYN_POLICY_EXACT=1 --recard @ 6ee4709 on the devbox: recard JSON byte-identical to the card"),
        limits=["Stand-in stage, not the lab arm; far below real table-tennis pace.",
                "Wall bounce uncalibrated (G-WALL open).", "At 20 ms the rally p10 drops to 2 returns.",
                "Failure modes: short returns, returns above the legal area, rim crossings.",
                "Gaps under about 0.03 are not to be read (expert numerics move up to 0.023)."]),
    "wallbadw": dict(
        embodiment_id="standin-3axis-paddle", engine="mujoco", claim="debug-only",
        stage="as wallta, RECOVER tier (DYN_WALL_PACE=slowbad): every 3rd wall rebound perturbed (speed x0.75-1.25, "
              "+-12 deg, +0-60 rad/s spin)",
        io=dict(inputs="148 = the wallta 143 + 5 variation inputs", outputs="5 = stage x / y / z + pitch / yaw setpoints",
                action_interface="travel clip DYN_WALL_TRAVEL_ACT=0.02 in the controls layer (D103)"),
        teacher="hand-written wall-rally expert in the same interface; DAgger fit weights perturbed-rebound states 4x. "
                "No reward stage.",
        audit=("pass (stand-in)", "paddle-table / -floor / -wall 0 every row; carriage inside the box 384 / 384"),
        frames=None,
        repro=("pass", "full card byte-identical on jh-l13-dyn-5 and actuator-1; devbox clean-worktree learned rows equal"),
        limits=["Stand-in stage, not the lab arm.", "Level with the expert on the mean, seed-dependent (not a learned win).",
                "Perturbed rebounds carry about half of the failed returns."]),
}

PER_SEED_REPRO = {
    "r2a17-s1": ("partial", "128-attempt re-run @ 4e1a457 on jh-l13-dyn-5: 0.305, 0 fails (card 0.289 at 768; sd about 0.04)"),
    "r2cpu-catch-s0": ("pass", "export/r2_runtime.py --n 100 --tick_hz 480 --mode deadline --latency 0.01 @ 8220270: "
                               "81 / 100 (card 81)"),
    "paddle2-slow-s2": ("partial", "--recard @ dyn 8220270 clean worktree, 256 attempts: 0.969 (card 0.974), 0 table touches"),
}
PER_SEED_AUDIT = {
    "r2a17-s1": ("pass", "tools/arm_audit.py --lib, every body pair every 2 ms, 24 attempts (training-loop.md 7.11.3)"),
}
PER_SEED_FRAMES = {
    "r2a17-s1": ("pass", "scratch/jh-l13-dyn/train5/armaudit/r2a17-s1-trained/frames_trained.png"),
    "r2cpu-catch-s0": ("pass (stand-in)", "plated successes and failures checked by eye (MANIFEST ## learned_cup)"),
    "paddle2-slow-s2": ("pass (stand-in)", "plates rec/paddle2-slow-s2-{trained,expert}/ (training-loop.md 7.10.5b)"),
}


# ---------------------------------------------------------------- judge cards
def _flat(d, pre=""):
    rows = []
    for k, v in d.items():
        if k in ("file", "doc", "exists", "md5"):
            continue
        key = f"{pre}{k}"
        if isinstance(v, dict):
            if "file" in v:
                continue
            rows += _flat(v, key + " / ")
        elif isinstance(v, list):
            rows.append((key, json.dumps(v)))
        else:
            rows.append((key, v))
    return rows


def judge_cards(cards):
    out = []

    def walk(name, d):
        f = d.get("file") or d.get("doc") or {}
        rows = _flat(d)
        if f or rows:
            out.append(dict(name=name, path=f.get("path", "see the sub-cards below"),
                            sha256=f.get("sha256", "n/a"), rows=rows))
        for k, v in d.items():
            if isinstance(v, dict) and "file" in v and k not in ("file", "doc"):
                walk(f"{name} / {k}", v)

    for n, d in cards.items():
        walk(n, d)
    return out


def score_pair(e):
    """(learned or impl 0 ms, 20 ms, expert 0 ms, expert 20 ms) from the first card that has them."""
    l0 = l20 = x0 = x20 = None
    for c in e["cards"].values():
        if not isinstance(c, dict):
            continue
        a, b = c.get("0ms") or {}, c.get("20ms") or {}
        if isinstance(a, dict):
            l0 = a.get("trained", l0) if l0 is None else l0
            x0 = a.get("expert", x0) if x0 is None else x0
        if isinstance(b, dict):
            l20 = b.get("trained", l20) if l20 is None else l20
            x20 = b.get("expert", x20) if x20 is None else x20
    return l0, l20, x0, x20


def headline(e, fam):
    s = e["select"]
    if e["kind"] == "compiled_rust_reflex":
        if fam == "rust-cupcatch":
            return ("Lob toss success, MuJoCo test bed, seeds 0-99, every attempt counted: 0 ms 79 / 100, 10 ms 75 / 100, "
                    "20 ms 71 / 100; held-out 1000-1099 at 10 ms 76 / 100. Hard toss 15-17 / 100.")
        return (f"T1350 run score (1/2 mean + 1/2 worst 2 of 5), 24 episodes = 120 attempts: nominal 10 ms "
                f"{s.get('score_nominal_10ms')}, 0 ms {s.get('score_0ms')}, 20 ms {s.get('score_20ms')}.")
    l0, l20, x0, x20 = score_pair(e)
    if fam == "r2cpu" and e["net_id"].endswith("s0"):
        pass
    t = f"Learned 0 ms / 20 ms: **{l0} / {l20}**"
    if x0 is not None or x20 is not None:
        t += f"; teacher (scripted / hand-written expert) on the same streams: {x0} / {x20}"
    else:
        note = e.get("expert_note")
        t += f"; teacher: {note}" if note else "; teacher row: not on this card"
    if fam in ("r2arm",):
        oc = e["cards"].get("original_1280") or {}
        if oc:
            t += (f". Original training eval (1,280 attempts, latency U[0, 20] ms): learned {oc.get('trained')} vs "
                  f"expert {oc.get('expert')}")
    if fam == "r2a17":
        ev = jload(os.path.join(os.path.dirname(e["net"]["file"]), "eval.json")) or {}
        if ev.get("trained"):
            t += (f". Training eval.json (768 attempts, latency U[0, 20] ms): learned {ev['trained']['mean_credit']} vs "
                  f"expert {ev['expert']['mean_credit']}")
            e.setdefault("_extra_cards", []).append(dict(
                name="training_eval_768 (eval.json, latency U[0, 20] ms)",
                path=os.path.join(os.path.dirname(e["net"]["file"]), "eval.json"),
                sha256=sha256(os.path.join(os.path.dirname(e["net"]["file"]), "eval.json")),
                rows=[(f"{k} / mean_credit", ev[k]["mean_credit"]) for k in ("trained", "expert", "zero", "warm_start")
                      if isinstance(ev.get(k), dict)] + [("attempts_per_row", ev["trained"]["attempts"])]))
    return t + "."


# ---------------------------------------------------------------- entry
def build_entry(src):
    e = json.loads(json.dumps(src))
    impl = e["id"].split("/", 1)[1]
    slug = slug_of(impl)
    fam = family_of(slug)
    s = seed_of(slug)
    F = FAM[fam]
    e["evidence_class"] = LEGACY.get(e["evidence_class"], e["evidence_class"])
    e["select"]["evidence_class"] = e["evidence_class"]
    if "also_evidence" in e:
        e["also_evidence"] = [LEGACY.get(x, x) for x in e["also_evidence"]]
    learned = e["kind"] == "learned_mlp"
    standin = e["evidence_class"] == "STANDIN_3AXIS_STAGE"
    e["net_id"] = slug
    e["card"] = f"cards/nets/{slug}.md"
    e["skill_card"] = (SKILL_CARD[f"r1-arm-stop/{'learned' if learned else 'compiled'}"]
                       if e["skill_id"] == "r1-arm-stop" else SKILL_CARD[e["skill_id"]])
    e["row_class"] = "learned_net" if learned else "compiled_reference"
    e["debug_only"] = standin
    if standin:
        e["banner"] = STANDIN_BANNER
    e["claim_status"] = F["claim"]
    e["claim_note"] = F.get("claim_note") or ("stand-in 3-axis stage; internal debug only, retired as a reported / "
                                              "filmed surface (the operator ruling 04:45Z Dec 3)")
    e["production_selectable"] = bool(e["eligible"] and not standin)
    e["embodiment_id"] = F["embodiment_id"]
    e["engine"] = F["engine"]
    e["stage"] = F["stage"] or FAM["rust-oracle"]["stage"]
    e["skill_summary"] = SKILL_SUMMARY[e["skill_id"]]
    e["evidence_note"] = {
        "LAB_ARM_PHYSX_960HZ": "The lab's 6-joint arm in the lab server's PhysX world at 960 Hz (lab-l13 9ddb6bf, "
                               "T1350): the reported / filmed truth.",
        "LAB_ARM_MUJOCO": "The lab arm's model in MuJoCo (the second engine). Not a PhysX result; never caption it "
                          "as PhysX 960 Hz.",
        "STANDIN_3AXIS_STAGE": "A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.",
    }[e["evidence_class"]]
    run_dir = os.path.dirname(e["net"]["file"]) if learned else None
    man = jload(os.path.join(run_dir, "manifest.json")) if learned else None
    e["recipe"] = recipe_for(fam, slug, s, e, man)
    if learned:
        e["data"] = data_for(fam, slug, e, man, run_dir)
        n = e["net"]
        Ls = n["layers"]
        parts = [Ls[i] * Ls[i + 1] + Ls[i + 1] for i in range(len(Ls) - 1)]
        assert sum(parts) == n["policy_params"], (slug, parts, n["policy_params"])
        e["arch"] = dict(summary=f"MLP {' -> '.join(map(str, Ls))}, fully connected (dyntrain/ppo.py ActorCritic pi head)",
                         layers=Ls, params=n["policy_params"],
                         param_breakdown=" + ".join(f"({Ls[i]} x {Ls[i + 1]} + {Ls[i + 1]})" for i in range(len(Ls) - 1))
                         + f" = {' + '.join(f'{p:,}' for p in parts)}",
                         file_params_total=n.get("file_params_total"),
                         value_head_params_unused_at_runtime=n.get("value_head_params_unused_at_runtime"),
                         hidden_activation=n["hidden_activation"], output_activation=n["output_activation"],
                         dtype=n.get("weights_dtype", "float32"), normalizer=n.get("obs_normalizer"))
        e["checkpoint"] = dict(path=n["file"], sha256=n["sha256"], bytes=n.get("bytes"))
        io = dict(F["io"])
        src_io = e.get("io") or {}
        if io.get("inputs") is None:
            io["inputs"] = src_io.get("inputs", "see the skill card")
        if io.get("outputs") is None:
            io["outputs"] = src_io.get("outputs", "see the skill card")
        e["io"] = io
    else:
        art = e["artifact"]
        objs = [dict(role=k, path=v["path"], sha256=v["sha256"]) for k, v in art.items() if isinstance(v, dict) and "sha256" in v]
        e["arch"] = dict(summary="compiled Rust reflex (crate jl-dyn-reflexes on jl-dyn-core), called through the pyo3 "
                                 "abi3 / C ABI v1 (obs 136 f64 -> cmd 20 f64) on every control tick", params=0,
                         objects=objs, built_from=art.get("built_from"))
        e["checkpoint"] = dict(path=art["object"]["path"], sha256=art["object"]["sha256"])
        e["data"] = dict(samples=None, samples_source="not applicable: no learned weights", train_wall_s=None,
                         wall_clock_source="not applicable: no training run")
        e["io"] = F["io"]
    e["teacher"] = F["teacher"]
    # judge
    jc = judge_cards(e["cards"])
    head = headline(e, fam)
    jc += e.pop("_extra_cards", [])
    def status(key, per):
        if slug in per:
            st, det = per[slug]
        elif F.get(key):
            st, det = F[key]
        else:
            st, det = None, None
        if key == "frames" and st is None:
            fr = e.get("frames")
            if isinstance(fr, dict) and fr.get("path"):
                st, det = ("pass (stand-in)" if standin else "pass"), fr["path"]
            elif isinstance(fr, list):
                st, det = "pass", ", ".join(x["path"] for x in fr)
        if key == "audit" and st is None and isinstance(e.get("contact_audit"), str):
            st, det = ("pass (stand-in)" if standin else "pass"), e["contact_audit"]
        return dict(status=st or "not on disk", detail=det or "no record found in the factory sources for this checkpoint")
    e["judge"] = dict(headline=head, cards=jc, audit=status("audit", PER_SEED_AUDIT),
                      frames=status("frames", PER_SEED_FRAMES), clean_repro=status("repro", PER_SEED_REPRO))
    e["limits"] = list(F["limits"])
    if e.get("why_not_eligible"):
        pass
    il = e.get("in_loop_latency")
    e["latency_note"] = il if isinstance(il, str) else None
    if not learned and e.get("timing"):
        t = e["timing"]
        e["latency_note"] = (f"PhysX hook per attempt: p50 median {t['p50_us_median']} us, p99 median {t['p99_us_median']} "
                             f"us, worst attempt p99 {t['p99_us_max']} us, worst tick {t['max_us_max']} us; budget "
                             f"{t['budget_us']} us")
    h = dict(HANDOFF[e["skill_id"]])
    h.update(warm_start_supported=False, blend_ms_default=40, verified_handoff_pairs=[],
             handoff_tests="not run (T-H1 bumpless continuity, T-H2 tracker continuity <= 2 ticks, T-H3 functional "
                           "chain, T-H4 anti-chatter): SkillMux is designed, not built",
             abi_v1_export=not learned,
             jane_selector_compatible=bool(not standin),
             selector_note=("debug-only stand-in: nets.select refuses it unless --allow-debug" if standin else
                            ("selectable by metadata; " + ("eligible" if e["eligible"] else "not eligible: " +
                                                           (e.get("why_not_eligible") or e["status"])))))
    e["handoff"] = h
    if fam == "rust-cupcatch":
        c10 = e["cards"]["mujoco_testbed_reflex3_480Hz"]["lob@10ms"]
        e["select"]["score_nominal_10ms"] = round(c10["successes"] / c10["attempts"], 4)
    e["select"].update(net_id=slug, debug_only=standin, claim_status=e["claim_status"], engine=e["engine"],
                       embodiment_id=e["embodiment_id"], production_selectable=e["production_selectable"],
                       row_class=e["row_class"])
    prov = [f"Built by `docs/reference/factory/tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json` "
            f"(entry `{e['id']}`, written by `tools/build_registry.py`)."]
    if e["recipe"].get("doc"):
        prov.append(f"Recipe doc: `{e['recipe']['doc']}`.")
    if learned and man:
        prov.append(f"Run manifest: `{os.path.join(run_dir, 'manifest.json')}`.")
    e["provenance"] = prov
    return e


# ---------------------------------------------------------------- uncarded checkpoint inventory
VOID = {"paddle-s": "VOID: first paddle world had no paddle-table contact (training-loop.md 7.10, Amendments 16-18)",
        "paddle-mid-s": "VOID: first paddle world had no paddle-table contact (training-loop.md 7.10, Amendments 16-18)",
        "r1arm-s": "VOID: old-world rung-1 arm card, blocker had no table contact (contact-audit.md)",
        "r1arm4-s": "VOID: old-world rung-1 arm card (training-loop.md 7.10 VOID list)",
        "r1lift-s": "NOT REPORTABLE: below target, no exact re-run, no audit of its own (BOARD.md 15:24Z Dec 2)",
        "wall-s": "superseded: the pre-travel-rule wall card broke the stage travel rule (training-loop.md 7.13.1)"}
TEST = re.compile(r"(cputest|speedtest|smoke|parity|avx2|-def$|-exact$|kmid-)")


def classify(run):
    for pre, why in VOID.items():
        if run.startswith(pre) and re.fullmatch(re.escape(pre) + r"\d", run):
            return why
    if TEST.search(run):
        return "smoke / speed / numerics test run; never a skill"
    return "trained but not carded in the factory registry (superseded, intermediate or tier not carded); see training-loop.md"


def inventory(registered):
    rows = []
    for root in (JH + "/dyn/ckpt", JH + "/dyn/train/runs"):
        for d, _, fs in sorted(os.walk(root)):
            for f in sorted(fs):
                if not f.endswith(".pt"):
                    continue
                p = os.path.join(d, f)
                if p in registered_paths:
                    continue
                h = sha256(p)
                reg_hit = [k for k, v in registered.items() if v == h]
                run = os.path.basename(d)
                why = (f"byte copy of registered net `{reg_hit[0]}`" if reg_hit else classify(run))
                if not reg_hit and f == "warm_start.pt" and any(os.path.dirname(x) == d for x in registered_paths):
                    why = "DAgger warm start inside a registered net's run dir (the carded file is the other one)"
                rows.append(dict(path=p, run=run, file=f, sha256=h, bytes=os.path.getsize(p), status=why))
    return rows


registered_paths = []


# ---------------------------------------------------------------- aggregates
def aggregates(entries, inv):
    L = [e for e in entries if e["kind"] == "learned_mlp"]
    C = [e for e in entries if e["kind"] != "learned_mlp"]
    p = sorted(e["arch"]["params"] for e in L)
    walls = [e["data"]["train_wall_s"] for e in L if e["data"]["train_wall_s"] is not None]
    B = [e["net"]["bench"] for e in L if (e.get("net") or {}).get("bench")]
    p50 = sorted(b["numpy_float64_us"]["p50"] for b in B)
    p99 = sorted(b["numpy_float64_us"]["p99"] for b in B)
    t50 = sorted(b["torch_float32_us"]["p50"] for b in B)
    t99 = sorted(b["torch_float32_us"]["p99"] for b in B)
    med = lambda xs: xs[len(xs) // 2] if len(xs) % 2 else round((xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2, 2)
    by = {}
    for e in entries:
        by[e["evidence_class"]] = by.get(e["evidence_class"], 0) + 1
    return dict(
        total_entries=len(entries), learned_nets=len(L), compiled_reflexes=len(C),
        skills=len({e["skill_id"] for e in entries}), by_evidence_class=by,
        debug_only=sum(e["debug_only"] for e in entries),
        learned_on_lab_arm_physx=sum(e["evidence_class"] == "LAB_ARM_PHYSX_960HZ" for e in L),
        learned_params_min=p[0], learned_params_max=p[-1], learned_params_total=sum(p),
        train_wall_s_recorded_total=round(sum(walls), 1), train_wall_runs_with_record=len(walls),
        train_wall_runs_without_record=len(L) - len(walls),
        bench_numpy_f64_us=dict(p50_median=med(p50), p50_range=[p50[0], p50[-1]], p99_median=med(p99),
                                p99_max=p99[-1]),
        bench_torch_f32_us=dict(p50_median=med(t50), p99_median=med(t99), p99_max=t99[-1]),
        compiled_physx_hook_us=dict(p50_median_range=[min(e["timing"]["p50_us_median"] for e in C if e.get("timing")),
                                                      max(e["timing"]["p50_us_median"] for e in C if e.get("timing"))],
                                    p99_median_range=[min(e["timing"]["p99_us_median"] for e in C if e.get("timing")),
                                                      max(e["timing"]["p99_us_median"] for e in C if e.get("timing"))],
                                    budget_us=2083.3),
        uncarded_checkpoint_files=len(inv), uncarded_run_dirs=len({os.path.dirname(r["path"]) for r in inv}),
        bench_source="factory microbenchmark (normalization + forward, batch 1, 1 thread, aarch64 devbox): "
                     "REGISTRY.json entries[*].net.bench; NOT in-loop",
        wall_source="per net data.train_wall_s (manifest.json es_wall_s / es_curve.csv / eval.json dagger wall_s); "
                    "a recorded lower bound, runs without a record count 0")


# ---------------------------------------------------------------- REGISTRY.md / SOURCES.md / skill cards
def fnum(v):
    return "n/a" if v is None else (f"{v:g}" if isinstance(v, float) else str(v))


def registry_md(reg):
    E = reg["entries"]
    A = reg["aggregate"]
    L = []
    w = L.append
    w("# Neural Net Factory registry (FACTORY v1)")
    w("")
    w(f"Canonical machine-readable registry: `REGISTRY.json` (schema `{reg['schema_version']}`, "
      "`registry.schema.json`). One row per net; every net has its own model card under `cards/nets/`. Built "
      f"{reg['built_utc']} by `tools/build_nets.py` from the audited factory registry (`tools/build_registry.py`). "
      "Every cited file with its sha256: [SOURCES.md](SOURCES.md). Pipeline: [PIPELINE.md](PIPELINE.md). Release "
      "numbers: [FACT-SHEET.md](FACT-SHEET.md).")
    w("")
    w(f"**{A['total_entries']} entries over {A['skills']} skills: {A['learned_nets']} learned nets and "
      f"{A['compiled_reflexes']} compiled lab-arm reflexes (reference / baseline rows, kept apart so comparisons stay "
      f"apples-to-apples). {A['debug_only']} entries are debug-only stand-in nets.** Learned nets with a PhysX 960 Hz "
      f"card: {A['learned_on_lab_arm_physx']}.")
    w("")
    w("## Evidence classes (never mixed in one sentence, caption or chart)")
    w("")
    w("| class | what it is | may be called the lab arm? |")
    w("|---|---|---|")
    w("| `LAB_ARM_PHYSX_960HZ` | the lab's 6-joint arm in the lab server's PhysX world at 960 Hz, lab-l13 @ 9ddb6bf, "
      "T1350. The reported / filmed truth | yes |")
    w("| `LAB_ARM_MUJOCO` | the lab arm's model in MuJoCo (the second engine) | only as \"lab arm model in MuJoCo\"; "
      "never as PhysX |")
    w(f"| `STANDIN_3AXIS_STAGE` | {STANDIN_BANNER} | **no** |")
    w("")
    w("The previous registry spelled the first class `LAB_ARM_PHYSX_960`; `evidence_class_legacy` in REGISTRY.json "
      "maps it.")
    w("")
    w("## Picking a net (Jane / tools)")
    w("")
    w("```")
    w("python3 -m nets.select --skill r1-arm-stop --engine physx-960          # production: eligible, never debug-only")
    w("python3 -m nets.select --skill r6a-standin-wall-rally --all --allow-debug --json   # stand-in, debug use only")
    w("python3 -m nets.train_skill --list-skills")
    w("```")
    w("")
    w("`nets.select` refuses every `debug_only: true` net unless `--allow-debug` is passed, and by default returns only "
      "`production_selectable` entries (eligible and not debug-only). Eligible is not deployed: "
      "`in_jane_library` is false for every entry.")
    w("")

    def table(rows, learned):
        if learned:
            w("| net (card) | skill | evidence class | claim status | params | 0 ms / 20 ms | teacher 0 / 20 ms | "
              "audit / frames / clean re-run | weights sha256 |")
            w("|---|---|---|---|---:|---|---|---|---|")
        else:
            w("| reflex (card) | skill | evidence class | role / claim status | nominal / 0 ms / 20 ms | audit / frames "
              "/ clean re-run | object sha256 |")
            w("|---|---|---|---|---|---|---|")
        for e in rows:
            j = e["judge"]
            st = f"{j['audit']['status']} / {j['frames']['status']} / {j['clean_repro']['status']}"
            if learned:
                l0, l20, x0, x20 = score_pair(e)
                w(f"| [`{e['net_id']}`]({e['card']}) | `{e['skill_id']}` | `{e['evidence_class']}` | {e['claim_status']} "
                  f"| {e['arch']['params']:,} | {fnum(l0)} / {fnum(l20)} | {fnum(x0)} / {fnum(x20)} | {st} | "
                  f"`{e['checkpoint']['sha256'][:16]}…` |")
            else:
                s = e["select"]
                w(f"| [`{e['net_id']}`]({e['card']}) | `{e['skill_id']}` | `{e['evidence_class']}` | `{e['status']}`, "
                  f"{e['claim_status']} | {fnum(s.get('score_nominal_10ms'))} / {fnum(s.get('score_0ms'))} / "
                  f"{fnum(s.get('score_20ms'))} | {st} | `{e['checkpoint']['sha256'][:16]}…` |")
        w("")

    w("## A. Compiled lab-arm reflexes (reference / baseline rows)")
    w("")
    w("Hand-written compiled Rust, ABI v1, no learned weights. `rust:oracle@1` is privileged (reference only); FR-dyn "
      "is the frozen gate baseline; `rust:trap@0.4` and `rust:cupcatch@0.5` are the eligible compiled skills. "
      "Cup-catch scores are lob success rates out of 1 (MuJoCo test bed), not T1350 run scores.")
    w("")
    table([e for e in E if e["row_class"] == "compiled_reference"], False)
    for ev, title in (("LAB_ARM_PHYSX_960HZ", "B. Learned nets, lab arm in PhysX 960 Hz"),
                      ("LAB_ARM_MUJOCO", "C. Learned nets, lab arm model in MuJoCo (not PhysX)"),
                      ("STANDIN_3AXIS_STAGE", "D. Learned nets, stand-in 3-axis stage (" + STANDIN_BANNER + ")")):
        rows = [e for e in E if e["row_class"] == "learned_net" and e["evidence_class"] == ev]
        w(f"## {title}")
        w("")
        if not rows:
            w("No entry yet. **Pending:** the A5 learned arm-stop MLP (PhysX 960 Hz, lab-l13 9ddb6bf), see "
              "`pending_hooks` in REGISTRY.json and the hook line in FACT-SHEET.md. Register it with "
              "`python3 -m nets.train_skill --register <spec.json> --result <result.json>`.")
            w("")
            continue
        table(rows, True)
    w("## E. Skill overviews")
    w("")
    for sk, path in sorted({(e["skill_id"], e["skill_card"]) for e in E}):
        ids = ", ".join(f"[`{e['net_id']}`]({e['card']})" for e in E if e["skill_card"] == path)
        w(f"- [{path}]({path}) (`{sk}`): {ids}")
    w("")
    w("## F. Every other checkpoint on disk (not carded, not selectable)")
    w("")
    w(f"{A['uncarded_checkpoint_files']} further `.pt` files in {A['uncarded_run_dirs']} run dirs under "
      "`dyn/ckpt` and `dyn/train/runs`: smoke tests, VOID / superseded cards, intermediate warm starts and byte copies. "
      "They are listed with sha256 and a reason in `REGISTRY.json` → `uncarded_inventory`. None of them may be "
      "quoted as a result; carding one means running the full PIPELINE.md loop and registering it.")
    w("")
    counts = {}
    for r in reg["uncarded_inventory"]:
        k = "byte copy of a registered net" if r["status"].startswith("byte copy") else r["status"].split(":")[0]
        counts[k] = counts.get(k, 0) + 1
    w("| reason | files |")
    w("|---|---:|")
    for k, v in sorted(counts.items(), key=lambda x: -x[1]):
        w(f"| {k} | {v} |")
    w("")
    w("## G. Rebuild")
    w("")
    w("```")
    w("cd /data/jane-hegemon && OPENBLAS_NUM_THREADS=1 timeout 900 scratch/jh-l13-dyn/train/venv/bin/python "
      "factory/tools/build_registry.py")
    w("cd <repo> && timeout 600 python3 docs/reference/factory/tools/build_nets.py && "
      "PYTHONPATH=. timeout 60 python3 -m unittest discover -s nets/tests")
    w("```")
    w("")
    return "\n".join(L)


def collect_refs(o, out, who):
    if isinstance(o, dict):
        if "path" in o and "sha256" in o and isinstance(o["sha256"], str) and len(o["sha256"]) == 64:
            out.setdefault(o["path"], [o["sha256"], set()])[1].add(who)
        for v in o.values():
            collect_refs(v, out, who)
    elif isinstance(o, list):
        for v in o:
            collect_refs(v, out, who)


def sources_md(reg):
    refs = {}
    for e in reg["entries"]:
        collect_refs({k: v for k, v in e.items() if k != "judge"}, refs, e["net_id"])
        for c in e["judge"]["cards"]:
            if c["sha256"] != "n/a":
                refs.setdefault(c["path"], [c["sha256"], set()])[1].add(e["net_id"])
    for k, v in reg["docs"].items():
        refs.setdefault(v["path"], [v["sha256"], set()])[1].add(f"doc:{k}")
    L = ["# Factory sources: every cited file with its sha256", "",
         f"Generated by `tools/build_nets.py` from `REGISTRY.json` (built {reg['built_utc']}). Each sha256 was computed "
         "from the file on disk at build time (the factory builder's values are carried over unchanged).", "",
         "| file | sha256 | cited by |", "|---|---|---|"]
    for p in sorted(refs):
        h, who = refs[p]
        L.append(f"| `{p}` | `{h}` | {', '.join(sorted(who))} |")
    L.append("")
    return "\n".join(L)


LINKS_BEGIN = "<!-- nets:per-net-cards begin (tools/build_nets.py) -->"
LINKS_END = "<!-- nets:per-net-cards end -->"


def update_skill_card(path, entries):
    t = open(path, encoding="utf-8").read()
    t = t.replace("LAB_ARM_PHYSX_960**", "LAB_ARM_PHYSX_960HZ**").replace("LAB_ARM_PHYSX_960 ", "LAB_ARM_PHYSX_960HZ ")
    t = t.replace("`LAB_ARM_PHYSX_960`", "`LAB_ARM_PHYSX_960HZ`")
    if LINKS_BEGIN in t:
        t = t[:t.index(LINKS_BEGIN)].rstrip("\n") + "\n" + t[t.index(LINKS_END) + len(LINKS_END):].lstrip("\n")
    standin = any(e["debug_only"] for e in entries)
    lines = t.split("\n")
    if standin and STANDIN_BANNER not in t:
        lines.insert(2, f"> **{STANDIN_BANNER}.**\n")
    blk = [LINKS_BEGIN, "## Per-net model cards", "",
           "Each net on this skill has its own card (architecture, exact train command, weights sha256, judge numbers, "
           "audit / frames / clean re-run status, handoff metadata):", ""]
    for e in entries:
        blk.append(f"- [`{e['net_id']}`](nets/{e['net_id']}.md): `{e['evidence_class']}`, {e['claim_status']}")
    blk += ["", "Registry: [REGISTRY.md](../REGISTRY.md) · pipeline: [PIPELINE.md](../PIPELINE.md)", LINKS_END, ""]
    # place the block right after the first heading paragraph block (before section 1)
    out = "\n".join(lines)
    i = out.find("\n## 1.")
    out = out[:i + 1] + "\n".join(blk) + "\n" + out[i + 1:] if i >= 0 else out + "\n" + "\n".join(blk)
    open(path, "w", encoding="utf-8").write(out)


DOCS = {"arm-stop-L13": DOC + "/arm-stop-L13.md", "training-loop": DOC + "/training-loop.md",
        "reflexes": DOC + "/reflexes.md", "xeng": DOC + "/xeng.md", "r1-exam": DOC + "/r1-exam.md",
        "runtime": DOC + "/runtime.md", "library-plan": DOC + "/arm-paddle-and-library-plan.md",
        "prereg": JH + "/research/L13/prereg.md", "BOARD": DOC + "/BOARD.md", "RULINGS": DOC + "/RULINGS.md",
        "lab-arm-plates": "/data/jane-film/dynamics/plates/lab_arm_factory/MANIFEST.md",
        "plates": "/data/jane-film/dynamics/plates/MANIFEST.md"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=JH + "/factory/REGISTRY.json")
    ap.add_argument("--out", default=os.path.abspath(os.path.join(HERE, "..")))
    ap.add_argument("--no-inventory", action="store_true")
    a = ap.parse_args()
    src = json.load(open(a.src))
    entries = [build_entry(x) for x in src["entries"]]
    prev = jload(os.path.join(a.out, "REGISTRY.json")) or {}
    kept = [x for x in prev.get("entries", []) if x.get("registered_by") == "nets.train_skill"
            and x["net_id"] not in {e["net_id"] for e in entries}]
    entries += kept   # nets registered with `python3 -m nets.train_skill --register` survive a rebuild
    reg_sha = {e["net_id"]: e["checkpoint"]["sha256"] for e in entries}
    registered_paths.extend(e["checkpoint"]["path"] for e in entries)
    inv = [] if a.no_inventory else inventory(reg_sha)
    inv = [r for r in inv if r["path"] not in registered_paths]
    ev = {LEGACY.get(k, k): v for k, v in src["evidence_classes"].items()}
    ev["STANDIN_3AXIS_STAGE"] = STANDIN_BANNER + " (the operator ruling 04:45Z Dec 3); never a lab-arm claim"
    ev["LAB_ARM_PHYSX_960HZ"] += "; the reported / filmed truth"
    reg = dict(
        schema_version="factory-registry/2", built_utc=BUILT_UTC,
        builder=dict(path="docs/reference/factory/tools/build_nets.py", upstream=src.get("builder"),
                     source_registry=dict(path=a.src, sha256=sha256(a.src), built_utc=src.get("built_utc"))),
        evidence_classes=ev, evidence_class_legacy=LEGACY,
        claim_status_values={"accepted": "carded, audited, and accepted / passed on its stated surface",
                             "preliminary": "carded, but too weak or too thinly re-run to report as a result",
                             "debug-only": "stand-in stage: internal debug only, never a reported or filmed surface",
                             "awaiting-physx": "carded on the lab arm in MuJoCo; PhysX 960 Hz card not done",
                             "reference-only": "privileged reference; never eligible, never Jane's result"},
        status_values=src["status_values"],
        selection_keys=["skill_id", "embodiment_id", "engine", "evidence_class", "status", "claim_status",
                        "debug_only", "eligible", "latency_ms"],
        pick_rule=("nets.select: filter on skill, embodiment (prefix), engine (prefix), evidence class, status; drop "
                   "debug_only unless allow_debug; by default keep production_selectable only (eligible and not "
                   "debug-only); rank by the score at the requested latency (0 / 10 / 20 ms), then latency p99. "
                   + src["pick_rule"].split(". ", 1)[1]),
        selector="nets/select.py", train_entry_point="nets/train_skill.py", schema="docs/reference/factory/registry.schema.json",
        docs={k: fref(p) for k, p in DOCS.items()},
        pending_hooks=[
            dict(id="A5-learned-arm-stop-physx", stream="A5", skill_id="r1-arm-stop", evidence_class="LAB_ARM_PHYSX_960HZ",
                 what="learned arm-stop MLP (an r1l13 seed exported through ABI v1 into the lab-server hook), carded in "
                      "PhysX 960 Hz on lab-l13 9ddb6bf with audit, frames and a clean re-run",
                 status="in flight", register_with="python3 -m nets.train_skill --register <spec.json> --result <result.json>"),
            dict(id="factory-hd-lab-arm-plates-cup-and-activations", stream="factory plates", skill_id="r2-arm-cup-catch",
                 evidence_class="LAB_ARM_PHYSX_960HZ",
                 what="HD lab-arm plates for cup catch and arm activations", status="in flight",
                 register_with="splice paths into FACT-SHEET.md hook lines")],
        aggregate=None, entries=entries, uncarded_inventory=inv)
    reg["aggregate"] = aggregates(entries, inv)
    out = a.out
    os.makedirs(os.path.join(out, "cards", "nets"), exist_ok=True)
    with open(os.path.join(out, "REGISTRY.json"), "w", encoding="utf-8") as f:
        json.dump(reg, f, indent=1, ensure_ascii=False)
        f.write("\n")
    for e in entries:
        with open(os.path.join(out, e["card"]), "w", encoding="utf-8") as f:
            f.write(cardmod.render(e))
    with open(os.path.join(out, "REGISTRY.md"), "w", encoding="utf-8") as f:
        f.write(registry_md(reg))
    with open(os.path.join(out, "SOURCES.md"), "w", encoding="utf-8") as f:
        f.write(sources_md(reg))
    for path in sorted({e["skill_card"] for e in entries}):
        if os.path.exists(os.path.join(out, path)):
            update_skill_card(os.path.join(out, path), [e for e in entries if e["skill_card"] == path])
    print(json.dumps(reg["aggregate"], indent=1))


if __name__ == "__main__":
    main()
