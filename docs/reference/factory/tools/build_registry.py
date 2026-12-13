#!/usr/bin/env python3
"""Build /data/jane-hegemon/factory/REGISTRY.json from files on disk (read-only on every source).

Every number in the registry is read here from an existing card / manifest / result file, except the
`bench` block, which this script measures itself (labelled as a factory microbenchmark).
Run:  timeout 900 /data/jane-hegemon/scratch/jh-l13-dyn/train/venv/bin/python factory/tools/build_registry.py
"""
import glob, hashlib, json, os, statistics as st, sys, time, platform, datetime
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")      # single-thread BLAS: the bench measures one core, as a tick would run

JH = "/data/jane-hegemon"
CK = f"{JH}/dyn/ckpt"
BOX = f"{JH}/scratch/jh-l13-dynexam/box"
SRC = f"{JH}/scratch/jh-l13-dynexam/src-b2a9e632"
OUT = f"{JH}/factory/REGISTRY.json"
BENCH = os.environ.get("FACTORY_BENCH", "1") == "1"


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def md5(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


def J(p):
    return json.load(open(p))


def src(path, note=""):
    """Provenance record for one file."""
    p = path if path.startswith("/") else f"{JH}/{path}"
    r = {"path": p, "exists": os.path.exists(p)}
    if r["exists"] and os.path.isfile(p):
        r["sha256"] = sha(p)
        r["md5"] = md5(p)
    if note:
        r["note"] = note
    return r


# --------------------------------------------------------------------------- learned-net introspection + bench
import numpy as np
import torch
torch.set_num_threads(1)


def net_info(pt):
    ck = torch.load(pt, map_location="cpu", weights_only=False)
    sd = ck["state_dict"]
    pi_w = [k for k in sd if k.startswith("pi.") and k.endswith(".weight")]
    pi_w.sort(key=lambda k: int(k.split(".")[1]))
    dims = [int(sd[pi_w[0]].shape[1])] + [int(sd[k].shape[0]) for k in pi_w]
    pi_params = sum(int(v.numel()) for k, v in sd.items() if k.startswith("pi."))
    v_params = sum(int(v.numel()) for k, v in sd.items() if k.startswith("v."))
    file_params = sum(int(v.numel()) for v in sd.values())
    if "norm" in ck:
        mean, var = np.asarray(ck["norm"][0]), np.asarray(ck["norm"][1])
    else:
        mean, var = np.asarray(ck["obs_mean"]), np.asarray(ck["obs_var"])
    info = {
        "file": pt, "sha256": sha(pt), "bytes": os.path.getsize(pt),
        "architecture": "MLP " + " -> ".join(map(str, dims)),
        "layers": dims, "hidden_activation": "tanh", "output_activation": "linear",
        "policy_params": pi_params, "value_head_params_unused_at_runtime": v_params,
        "file_params_total": file_params, "weights_dtype": str(sd[pi_w[0]].dtype).replace("torch.", ""),
        "obs_normalizer": f"running mean/var ({mean.shape[0]}-dim, float64), std floor 0.01, clip +-10",
        "source_of_layout": "dyn/train/dyntrain/ppo.py ActorCritic: Linear,Tanh,Linear,Tanh,Linear (pi head)",
    }
    if BENCH:
        info["bench"] = bench(sd, mean, var, pi_w)
    return info


def bench(sd, mean, var, pi_w, n=2000, warm=200):
    W = [sd[k].numpy().astype(np.float32) for k in pi_w]
    B = [sd[k.replace(".weight", ".bias")].numpy().astype(np.float32) for k in pi_w]
    lin = []
    for w, b in zip(W, B):
        l = torch.nn.Linear(w.shape[1], w.shape[0])
        with torch.no_grad():
            l.weight.copy_(torch.from_numpy(w)); l.bias.copy_(torch.from_numpy(b))
        lin.append(l)
    net = torch.nn.Sequential(lin[0], torch.nn.Tanh(), lin[1], torch.nn.Tanh(), lin[2]).eval()
    rng = np.random.default_rng(0)
    xs = (mean + np.sqrt(var) * rng.standard_normal((n + warm, mean.shape[0]))).astype(np.float64)
    sdv = np.sqrt(var + 1e-4)
    t_all, t_np = [], []
    with torch.no_grad():
        for i in range(n + warm):
            t0 = time.perf_counter_ns()
            o = np.clip((xs[i] - mean) / sdv, -10, 10).astype(np.float32)
            y = net(torch.from_numpy(o)[None])
            t1 = time.perf_counter_ns()
            if i >= warm:
                t_all.append((t1 - t0) / 1000)
    # numpy float64 path (as an exported tick would run it: no torch)
    W64 = [w.astype(np.float64) for w in W]; B64 = [b.astype(np.float64) for b in B]
    for i in range(n + warm):
        t0 = time.perf_counter_ns()
        h = np.clip((xs[i] - mean) / sdv, -10, 10)
        h = np.tanh(W64[0] @ h + B64[0]); h = np.tanh(W64[1] @ h + B64[1]); y = W64[2] @ h + B64[2]
        t1 = time.perf_counter_ns()
        if i >= warm:
            t_np.append((t1 - t0) / 1000)
    q = lambda a, p: float(np.percentile(a, p))
    return {
        "what": "factory microbenchmark: normalization + policy forward pass, batch 1, 1 thread, synthetic inputs drawn "
                "from the checkpoint's own normalizer statistics (seed 0); NOT an in-loop measurement",
        "host": f"{platform.machine()} {platform.node()} (shared, loaded devbox; BLAS 1 thread)", "calls": n,
        "torch_float32_us": {"p50": round(q(t_all, 50), 1), "p99": round(q(t_all, 99), 1)},
        "numpy_float64_us": {"p50": round(q(t_np, 50), 1), "p99": round(q(t_np, 99), 1)},
    }


def card_lat(path, keys=("trained", "expert", "zero")):
    d = J(path)
    if "by_latency_ms" in d:
        return {f"{l}ms": {k: d["by_latency_ms"][l][k]["mean_credit"] for k in keys if k in d["by_latency_ms"][l]}
                for l in d["by_latency_ms"]} | {"attempts_per_row": d["by_latency_ms"]["0"]["trained"]["attempts"]}
    out = {}
    for k, v in d.items():
        if isinstance(v, dict) and "mean_credit" in v and "@" in k:
            who, lat = k.split("@")
            out.setdefault(lat, {})[who] = v["mean_credit"]
            out["attempts_per_row"] = v.get("attempts")
    return out


# --------------------------------------------------------------------------- PhysX T1350 (lab-l13 9ddb6bf)
def t1350_full(path):
    d = J(path)["results"]
    by, rules, att, succ, miss, over, ticks, seeds = {}, {}, 0, 0, 0, 0, 0, []
    p99, excess, ballpk, sus = [], 0.0, [], []
    for r in d:
        by.setdefault(r["_scenario"], []).append(r["dyn"]["run_score"])
        seeds.append(r["_seed"])
        for k, v in r["dyn"]["fail_by_rule"].items():
            rules[k] = rules.get(k, 0) + v
        for a in r["dyn"]["attempts"]:
            att += 1; succ += a["success"]; miss += a["missed"]; over += a["overruns"]; ticks += a["ticks"]
            p99.append(a["reflex_p99_us"]); excess = max(excess, max(a["max_excess_deg"]))
            ballpk.append(a["ball_peak_N"]); sus.append(a["ball_sustained_N"])
    allv = [x for v in by.values() for x in v]
    return {
        "episodes": len(d), "valid": sum(r["valid"] for r in d), "attempts": att, "successes": succ,
        "run_score_by_condition": {k.split("/")[1]: round(st.mean(v), 4) for k, v in by.items()},
        "run_score_overall": round(st.mean(allv), 4),
        "fail_by_rule": rules, "missed_ticks": miss, "overruns": over, "ticks": ticks,
        "joint_range_max_excess_deg": excess,
        "ball_peak_N_max_reported": max(ballpk), "ball_sustained50ms_N_max": max(sus),
        "seeds": [min(seeds), max(seeds)],
        "engine": sorted({r["engine"] for r in d}), "lab_commit": sorted({r["lab_commit"] for r in d}),
        "reflex_reports": sorted({r["reflex"]["reports"] for r in d}),
        "package_sha256": sorted({r["package_sha256"] for r in d}),
        "reset_tier": sorted({r["reset_tier"] for r in d}),
        "per_attempt_reflex_p99_us": {"median": round(st.median(p99), 1), "max": round(max(p99), 1)},
    }


def t1350_postfix(path):
    d = J(path)
    c = d["card"]
    return {"gate": d["gate"], "rule": d["rule"], "run_score_overall": d["mean"], "pass": d["pass_"],
            "run_score_by_condition": {k.split("/")[1]: v for k, v in d["per_scenario"].items()},
            "attempts": c["attempts"], "successes": c["successes"], "fail_by_rule": c["fail_by_rule"],
            "joint_range_inside": f'{c["joint_range"]["inside"]}/{c["joint_range"]["of"]}',
            "strikes": c["strikes"], "self": c["self"], "missed_ticks": c["missed"],
            "overruns": c["overruns"], "ticks": c["ticks"],
            "ball_sustained50ms_N_max": c["ball_sustained_max_N"], "ball_peak_N_max_reported": c["ball_peak_max_N"],
            "episodes": d["episodes"], "valid": d["valid"]}


def hook_timing(tag_glob):
    p50, p99, mx = [], [], []
    for f in glob.glob(f"{BOX}/*/{tag_glob}/**/rows.jsonl", recursive=True):
        for line in open(f):
            r = json.loads(line)
            h = r.get("hook", {})
            if "p50_us" in h:
                p50.append(h["p50_us"]); p99.append(h["p99_us"]); mx.append(h["max_us"])
    return {"what": "lab-server hook timing per attempt (rows.jsonl hook.p50_us / p99_us / max_us), PhysX lab box",
            "attempts": len(p50), "p50_us_median": round(st.median(p50), 1), "p50_us_min": round(min(p50), 1),
            "p99_us_median": round(st.median(p99), 1), "p99_us_max": round(max(p99), 1),
            "max_us_max": round(max(mx), 1), "budget_us": 2083.3}


def audit_line(path):
    d = J(path)
    rows = {r["pair"]: r for r in d["table"]}
    pick = lambda name: {k: rows[name][k] for k in ("status", "max_pen_mm", "attempts_over_1mm", "successes_over_1mm")}
    arm_pairs = [p for p in rows if p.startswith("arm_links") or p.startswith("hand") or p.startswith("floor - hand")
                 or p.startswith("fingers - t") or p.startswith("fingers - floor")]
    return {"card_line": d["card_line"], "pairs_checked": d["pairs_checked"],
            "zero_pose_overlaps": d["zero_pose_overlaps"],
            "fingers_fingers_no_contact": pick("fingers - fingers [no contact]"),
            "ball_fingers": pick("ball - fingers"), "ball_floor": pick("ball - floor"),
            "arm_hand_finger_vs_table_floor_self_max_pen_mm": max(rows[p]["max_pen_mm"] for p in arm_pairs),
            "reading": "the only no-contact pair crossed is the gripper's own finger-finger hull pair (excluded by "
                       "ruling: closed hulls overlap ~6 mm at rest by design), which is why the script prints "
                       "'0 clean'; every arm/hand/finger vs table/floor/self pair 0.0 mm; ball-floor depth = balls that "
                       "rolled off the table and fell (no ground under the cell), all failed attempts"}


def build():
    E = []
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")

    # ======================= Lab arm, PhysX 960 Hz, T1350 (lab-l13 9ddb6bf) ========================
    oc, og = t1350_full(f"{BOX}/oracle_c1_24.json"), t1350_full(f"{BOX}/oracle_gen_24.json")
    E.append({
        "id": "r1-arm-stop/rust-oracle@1", "skill_id": "r1-arm-stop", "kind": "compiled_rust_reflex",
        "name": "rust:oracle@1 (privileged-state straight-line intercept / stop oracle, config c1b)",
        "evidence_class": "LAB_ARM_PHYSX_960", "embodiment": "lab-arm-6dof (left arm, closed gripper)",
        "target_engine": "physx", "physics_hz": 960, "tick_hz": 240, "per_tick_budget_us": 2083.3,
        "status": "reference_only", "eligible": False,
        "why_not_eligible": "privileged: exact ball state and exact rolling deceleration, which no candidate gets; "
                              "reference line for gate G-D5, never exposed to Jane (oracle.json 'what')",
        "artifact": {"object": src(f"{SRC}/tasks/T1350/ref/oracle_rs.abi3.so"),
                     "config": src(f"{SRC}/tasks/T1350/ref/oracle.json"),
                     "built_from": "dyn-reflex 3231bb0 + oracle patch (scratch/jh-l13-dyn-oracle/oracle.patch); "
                                   "jane-hegemon main b2a9e632 tree (scratch/jh-l13-dynexam/src-b2a9e632)"},
        "lab": {"lab_commit": "9ddb6bf", "task": "T1350", "package_sha256": oc["package_sha256"][0]},
        "cards": {
            "gate_24": {"file": src(f"{BOX}/oracle_c1_24.json"), "seeds": "980000-980007 / 980040-980047 / 980080-980087", **oc},
            "generalization_24": {"file": src(f"{BOX}/oracle_gen_24.json"), "seeds": "982000-982007 / 982040-982047 / 982080-982087 (unseen by c1 and c1b, report-only)", **og},
            "twin_precheck_c1b": {"file": src(f"{JH}/scratch/jh-l13-dyn-oracle/REPORT_c1b.md"),
                                  "values": "nominal 34/40 attempts 0.7375, v:lat0 0.5938, v:lat20 0.5938 (MuJoCo twin, aarch64 devbox)"},
        },
        "gate_G_D5": {"rule": "nominal mean >= 0.60 AND >= FR-dyn nominal 0.4062 + 0.15 (= 0.5562); 0 rule violations; <= 1% missed ticks (prereg Amendments 22/25/26)",
                      "value": oc["run_score_by_condition"]["nominal"],
                      "meets_bar_by_file_numbers": True,
                      "ratification": "no Hegemon/overseer acceptance line for this run found on disk at build time (prereg.md ends at Amendment 26, 02:56Z Dec 3)"},
        "geometric_cap_note": "prereg Amendment 25: every straight-line stop policy on unchanged T1350 is capped at 0.7812 nominal (5 of 40 nominal paths never enter the band); the oracle's nominal 0.7812 equals that cap",
        "timing": hook_timing("oracle_c1_[01]") | {"twin_note": "the '7 us p50 / 261 us p99' figure is the aarch64 MuJoCo TWIN (REPORT_c1.md), not PhysX"},
        "contact_audit": {"file": src(f"{BOX}/audit_oracle_c1.json"), **audit_line(f"{BOX}/audit_oracle_c1.json")},
        "contact_audit_gen": {"file": src(f"{BOX}/audit_oracle_gen.json"), **audit_line(f"{BOX}/audit_oracle_gen.json")},
        "frames": "no frame sheet on disk for the oracle_c1 / oracle_gen runs (per-tick arm states saved: box/x_oracle_c1_*/arm/*.npz)",
    })
    fr = t1350_postfix(f"{BOX}/frdyn_24.postfix.json")
    E.append({
        "id": "r1-arm-stop/fr-dyn-r1", "skill_id": "r1-arm-stop", "kind": "compiled_rust_reflex",
        "name": "FR-dyn/R1 (frozen classical reference: rust:trap@0.4 object with modest settings, tracker only)",
        "label_note": "the order brief calls this 'rust:frdyn@0.1'; on disk the reference is named 'FR-dyn/R1' and its object reports 'rust:trap@0.4' (frdyn.json)",
        "evidence_class": "LAB_ARM_PHYSX_960", "embodiment": "lab-arm-6dof (left arm, closed gripper)",
        "target_engine": "physx", "physics_hz": 960, "tick_hz": 240, "per_tick_budget_us": 2083.3,
        "status": "frozen_reference", "eligible": False,
        "why_not_eligible": "frozen K_D,ref baseline for the dynamics gates; 'not Jane's code and never in her library (P-6)'",
        "artifact": {"object": src(f"{SRC}/tasks/T1350/ref/jldyn_rs.abi3.so"), "config": src(f"{SRC}/tasks/T1350/ref/frdyn.json"),
                     "built_from": "dyn-reflex 3231bb0 (x86_64 cross build, floor toolchain rust-989d3b5662b6)"},
        "lab": {"lab_commit": "9ddb6bf", "task": "T1350"},
        "cards": {"gate_24": {"file": src(f"{BOX}/frdyn_24.postfix.json"), **fr}},
        "timing": hook_timing("frdyn[01]"),
        "contact_audit": {"file": src(f"{BOX}/audit_frdyn.json"), **audit_line(f"{BOX}/audit_frdyn.json")},
        "frames": src(f"{BOX}/frames_frdyn0.png"),
    })
    tr = t1350_postfix(f"{BOX}/trap04_24.postfix.json")
    xj = J(f"{JH}/scratch/jh-l13-dyn/xeng5/out/judge_T04.json")["summary"]
    r3 = {}
    for task in ("trap", "lob", "hard"):
        for lat in (0, 10, 20):
            f = f"{JH}/scratch/jh-l13-dyn/reflex3/cards/{task}_lat{lat}_r3_s0_sc1.json"
            if os.path.exists(f):
                s = J(f)["summary"]
                r3[f"{task}@{lat}ms"] = {"file": src(f), "successes": s["successes"], "attempts": s["attempts"],
                                         "missed": s["missed"], "joint_range_inside": s["joint_range"].get("inside") if isinstance(s["joint_range"], dict) else None,
                                         "tick_us": s.get("tick_us")}
        f = f"{JH}/scratch/jh-l13-dyn/reflex3/cards/{task}_lat10_r3_s1000_sc1.json"
        if os.path.exists(f):
            s = J(f)["summary"]
            r3[f"{task}@10ms_heldout1000"] = {"file": src(f), "successes": s["successes"], "attempts": s["attempts"]}
    E.append({
        "id": "r1-arm-stop/rust-trap@0.4", "skill_id": "r1-arm-stop", "kind": "compiled_rust_reflex",
        "name": "rust:trap@0.4 (compiled rolling-ball stop reflex, re-planned inside the joint reference ranges)",
        "evidence_class": "LAB_ARM_PHYSX_960", "also_evidence": ["LAB_ARM_MUJOCO"],
        "embodiment": "lab-arm-6dof (left arm, closed gripper)", "target_engine": "physx",
        "physics_hz": 960, "tick_hz": 240, "per_tick_budget_us": 2083.3,
        "status": "verified_physx", "eligible": True,
        "artifact": {"object": src(f"{SRC}/tasks/T1350/ref/jldyn_rs.abi3.so"), "config": src(f"{SRC}/tasks/T1350/ref/trap04.json"),
                     "knobs": src(f"{SRC}/tasks/T1350/ref/trap04_knobs.json"),
                     "built_from": "dyn-reflex branch jh-l13-dyn-reflex @ 3231bb0 (worktree /data/jane-hegemon/wt/dyn-reflex), crate runtime/crates/jl-dyn-reflexes; x86_64 object sha256 85245502, bit-identical rebuild from the clean worktree reflex3/wt-repro"},
        "lab": {"lab_commit": "9ddb6bf", "task": "T1350"},
        "cards": {
            "T1350_gate_24 (report only)": {"file": src(f"{BOX}/trap04_24.postfix.json"), **tr},
            "xeng5_physx960_vs_mujoco_seeds1100-1199_10ms": {
                "file": src(f"{JH}/scratch/jh-l13-dyn/xeng5/out/judge_T04.json"),
                "doc": src(f"{JH}/research/L13/dynamics/xeng.md", "section 10.1 XENG5 VERDICT"),
                "physx_successes": xj["physx"]["success"], "physx_n": xj["physx"]["n"], "physx_in_range": xj["physx"]["in_range"],
                "physx_fail_by_rule": xj["physx"]["fail_by_rule"],
                "mujoco_successes": xj.get("mujoco", {}).get("success"), "verdict": "PASS (xeng.md 10.1: +0.01, agree 93/100, McNemar p 1.0)",
                "missed_ticks_physx": "0 of 99,880 (xeng.md 10.1)"},
            "mujoco_testbed_reflex3_480Hz": {"doc": src(f"{JH}/research/L13/dynamics/reflexes.md", "section 0a; accepted by Hegemon 12:03Z Dec 2 (BOARD.md)"),
                                            **{k: v for k, v in r3.items() if k.startswith("trap")}},
        },
        "timing": hook_timing("trap[01]") | {"mujoco_testbed_tick_us_p50_p99": "8.7-9.5 / 317-323 (reflexes.md 0a, 480 Hz, budget 1042 us)"},
        "contact_audit": {"file": src(f"{BOX}/audit_trap04.json"), **audit_line(f"{BOX}/audit_trap04.json")},
        "frames": [src(f"{BOX}/frames_trap0.png"), src(f"{JH}/scratch/jh-l13-dyn/xeng5/frames/physx960_trap04.png"),
                   src(f"{JH}/scratch/jh-l13-dyn/reflex3/frames/trap_lat10_r3.png")],
        "reproduce": "PhysX: research/L13/dynamics/xeng.md 10.3 'reproduce'; MuJoCo test bed: reflexes.md 0a 'reproduce' "
                     "(clean worktree of dyn 3231bb0: RECARD_OUT=<dir> JLDYN_SO=<wt-repro>/runtime/lib/jldyn_rs.abi3.so python tools/recard.py --task trap --ver r3 --lat 0.01 --first 0 --n 100 --procs 3)",
    })

    # ======================= Lab arm, MuJoCo (compiled cup catch) ========================
    E.append({
        "id": "r2-arm-cup-catch/rust-cupcatch@0.5", "skill_id": "r2-arm-cup-catch", "kind": "compiled_rust_reflex",
        "name": "rust:cupcatch@0.5 (compiled cup catch of tossed balls, lob and hard tosses)",
        "evidence_class": "LAB_ARM_MUJOCO", "embodiment": "lab-arm-6dof with cup tool", "target_engine": "mujoco",
        "physics_hz": 4800, "tick_hz": 480, "per_tick_budget_us": 1041.7,
        "status": "verified_mujoco_only", "eligible": True,
        "physx_status": "no PhysX card: ball-in-cup is judged by MuJoCo (P-1); 'Cup pair not possible in PhysX yet' (BOARD.md 13:46Z Dec 2)",
        "artifact": {"built_from": "dyn-reflex branch jh-l13-dyn-reflex @ 3231bb0, lib jldyn_rs.abi3.so (reflex3 build)",
                     "object": src(f"{JH}/scratch/jh-l13-dyn/reflex3/lib/jldyn_rs.abi3.so")},
        "cards": {"mujoco_testbed_reflex3_480Hz": {"doc": src(f"{JH}/research/L13/dynamics/reflexes.md", "section 0a; accepted by Hegemon 12:03Z Dec 2"),
                                                   **{k: v for k, v in r3.items() if not k.startswith("trap")}}},
        "contact_audit": "reflexes.md 0a: no no-contact arm pair crossed > 1 mm except the excluded finger-finger hull pair; arm links / hand / cup vs table 0 attempts within 1 mm; 1,200 of 1,200 attempts inside the joint ranges",
        "frames": [src(f"{JH}/scratch/jh-l13-dyn/reflex3/frames/lob_lat10_r3.png"), src(f"{JH}/scratch/jh-l13-dyn/reflex3/frames/hard_lat10_r3.png")],
        "reproduce": "reflexes.md 0a: clean worktree of dyn 3231bb0, python tools/recard.py --task lob|hard --ver r3 --lat 0.01 --first 0 --n 100 --procs 3",
    })

    # ======================= Lab arm, MuJoCo, learned ========================
    for s in (0, 1, 2):
        d = f"{CK}/actuator-1/t9/ec386e8/train/runs/r1l13-s{s}"
        c = J(f"{d}/card_exact_384.json")
        E.append({
            "id": f"r1-arm-stop/learned-r1l13-s{s}", "skill_id": "r1-arm-stop", "kind": "learned_mlp",
            "name": f"r1l13-s{s} (learned arm stop, L13 band; DAgger warm start + 20 min ES)",
            "evidence_class": "LAB_ARM_MUJOCO", "embodiment": "lab-arm-6dof MJCF with the foam blocker mounted on the hand (H2)",
            "target_engine": "mujoco", "physics_hz": 2000, "decision_hz": 50,
            "status": "carded_mujoco_awaiting_physx", "eligible": False,
            "why_not_eligible": "no PhysX 960 Hz card and no lab-hook export for this checkpoint yet; below the scripted expert on 3 of 3 seeds",
            "net": net_info(f"{d}/policy.pt"),
            "io": {"inputs": "136 = tracker history 24 x (x, y, z, age, delivered) + tool position 3 + tool velocity 3 + previous action 2 + 1 + least-squares ball estimate 7 (dyntrain/task.py obs_dim)",
                   "outputs": "2 = blocker target offset from home in the table plane (low-pass, ACT_SCALE), turned into joint targets by LM IK (DYN_ARM_IK=lm) for the recorded position servos"},
            "train": {"commit": "dyn ec386e8", "manifest": src(f"{d}/manifest.json"), "algo": "DAgger (6 rounds) from the scripted expert, then ES 20 min (antithetic, rank-normalized, Adam)"},
            "cards": {"exact_384": {"file": src(f"{d}/card_exact_384.json"), **{f"{l}ms": {k: c["by_latency_ms"][l][k]["mean_credit"] for k in ("trained", "expert", "zero")} for l in c["by_latency_ms"]}, "attempts_per_row": 384}},
            "contact_audit": "arm-stop-L13.md 4: every body pair, 128 attempts; no no-contact pair crossed > 1 mm; deepest 0.3 mm; arm links on table/floor 0.0 mm" + ("; ONE self-contact (blocker into base link, 4.2 mm) in ~400 attempts per latency, a failed attempt" if s == 1 else ""),
            "frames": src(f"{d}/aud_trained/frames_trained.png"),
            "doc": src(f"{JH}/research/L13/dynamics/arm-stop-L13.md", "section 4"),
            "reproduce": "arm-stop-L13.md 4 'reproduce' (git worktree of dyn ec386e8, DYN_EXPERT_EXACT=1 DYN_POLICY_EXACT=1 python tools/eval_policy.py <copy of runs/r1l13-sS> --backend arm --labels trained --latencies 0,0.02 --n 128 --attempts 384 with the listed DYN_* switches)",
        })
    r2arm = [("s0", "r2arm2-catch-s0", f"{CK}/jh-l13-dyn-5/r2arm2-catch-s0", f"{CK}/actuator-1/a17-r2arm2-catch-s0/eval_a17.json"),
             ("s1", "r2arm-catch-s1", f"{CK}/jh-l13-dyn-5/r2arm-catch-s1", f"{CK}/actuator-1/a17-r2arm-catch-s1/eval_a17.json"),
             ("s2", "r2arm-catch-s2", f"{CK}/jh-l13-dyn-5/r2arm-catch-s2", f"{CK}/actuator-1/a17-r2arm-catch-s2/eval_a17.json")]
    for seed, run, d, a17 in r2arm:
        E.append({
            "id": f"r2-arm-cup-catch/learned-{run}", "skill_id": "r2-arm-cup-catch", "kind": "learned_mlp",
            "name": f"{run} (learned cup catch on the lab arm, seed {seed[1]})",
            "evidence_class": "LAB_ARM_MUJOCO", "embodiment": "lab-arm-6dof MJCF with the trainer's R2 cup on a 90 deg hand bracket",
            "target_engine": "mujoco", "physics_hz": 2000, "decision_hz": 50,
            "status": "carded_mujoco_weak", "eligible": False,
            "why_not_eligible": "credit 0.23-0.30: above the (weak) scripted expert, far from a usable catch; trained under the old excludes, re-carded (not retrained) with self-collision on; no PhysX card",
            "net": net_info(f"{d}/policy.pt"),
            "io": {"inputs": "137 = tracker history 24 x 5 + cup position 3 + cup velocity 3 + previous action 3 + 1 + LS ball estimate 7 (dyntrain/task.py obs_dim)",
                   "outputs": "3 = cup target offset from home in x / y / z (low-pass), LM IK to the recorded position servos"},
            "cards": {"amendment17_selfcol_640": {"file": src(a17), **card_lat(a17)},
                      "original_1280": {"file": src(f"{d}/eval.json"), **{k: v["mean_credit"] for k, v in J(f"{d}/eval.json").items() if isinstance(v, dict) and "mean_credit" in v}}},
            "contact_audit": "BOARD.md 07:19Z / 07:39Z Dec 2 (contact-audit.md): cup-table and cup-floor 0.0 mm, arm links vs table/floor 0.0 mm, arm self contact 0; R2 recorded arm STANDS",
            "frames": src(f"{CK}/actuator-1/audit-r2arm2-catch-s0/frames_trained.png") if seed == "s0" else "frames for s0 only (audit-r2arm2-catch-s0/frames_trained.png)",
            "doc": src(f"{JH}/research/L13/dynamics/training-loop.md", "7.10.2 / 7.10.2b"),
        })
    for s in (0, 1, 2):
        d = f"{CK}/actuator-1/t5/4e1a457/train/runs/r2a17-s{s}"
        E.append({
            "id": f"r2-arm-cup-catch/learned-r2a17-s{s}", "skill_id": "r2-arm-cup-catch", "kind": "learned_mlp",
            "name": f"r2a17-s{s} (cup catch on the lab arm, RETRAINED with self-collision on)",
            "evidence_class": "LAB_ARM_MUJOCO", "embodiment": "lab-arm-6dof MJCF with the trainer's R2 cup",
            "target_engine": "mujoco", "physics_hz": 2000, "decision_hz": 50,
            "status": "carded_mujoco_weak", "eligible": False,
            "why_not_eligible": "credit 0.23-0.29; no PhysX card",
            "net": net_info(f"{d}/policy.pt"),
            "cards": {"eval_latency_768": {"file": src(f"{d}/eval_latency.json"), **card_lat(f"{d}/eval_latency.json")}},
            "doc": src(f"{JH}/research/L13/dynamics/training-loop.md", "7.11.3"),
        })

    # ======================= Stand-in 3-axis stage (internal debug only) ========================
    STANDIN = {"evidence_class": "STANDIN_3AXIS_STAGE", "standin_label": "stand-in / internal debug only (the operator ruling 04:45Z Dec 3)",
               "embodiment": "stand-in 3-axis Cartesian stage (not the lab arm)", "target_engine": "mujoco",
               "eligible": False, "why_not_eligible": "stand-in embodiment; development benchmark only"}
    cupruns = [(0, f"{CK}/jh-l13-dyn-1/r2cpu-catch-s0"), (1, f"{CK}/jh-l13-dyn-5/r2cpu-catch-s1"), (2, f"{CK}/jh-l13-dyn-1/r2cpu-catch-s2")]
    for s, d in cupruns:
        e = {"id": f"r2-standin-cup-catch/learned-r2cpu-catch-s{s}", "skill_id": "r2-standin-cup-catch", "kind": "learned_mlp",
             "name": f"r2cpu-catch-s{s} (learned_cup; stage carries a cup)", **STANDIN, "physics_hz": 2000, "decision_hz": 50,
             "status": "carded_standin", "net": net_info(f"{d}/policy.pt"),
             "cards": {"cpu_1280": {"file": src(f"{d}/eval_latency.json"), **card_lat(f"{d}/eval_latency.json")}}}
        if s == 0:
            rt = {}
            for lat in (0, 10, 20):
                f = f"{JH}/dyn/train/runs/r2cpu-catch-s0/runtime_trained_480hz_deadline_lat{lat}.json"
                r = J(f); rt[f"{lat}ms"] = {"file": src(f), "successes": r["successes"], "episodes": r["episodes"],
                                            "tick_p50_us": r["tick_p50_us"], "tick_p99_us": r["tick_p99_us"],
                                            "missed": r["missed"], "ticks": r["ticks"]}
                fe = f"{JH}/dyn/train/runs/r2cpu-catch-s0/runtime_expert_480hz_deadline_lat{lat}.json"
                if os.path.exists(fe):
                    rt[f"{lat}ms"]["expert_successes"] = J(fe)["successes"]
            e["cards"]["runtime_480Hz_deadline_seeds0-99"] = rt
            e["physics_hz_runtime"] = 4800; e["tick_hz_runtime"] = 480
            e["contact_audit"] = "BOARD.md 07:39Z Dec 2 / contact-audit.md: stand-in R2 cup 84 / 81 / 77 STANDS (cup never within 191 mm of the table)"
            e["plates"] = src("/data/jane-film/dynamics/plates/MANIFEST.md", "## learned_cup")
        E.append(e)
    for s in (0, 1, 2):
        d = f"{CK}/actuator-1/paddle2-slow-s{s}"
        E.append({"id": f"r4-standin-paddle-target/learned-paddle2-slow-s{s}", "skill_id": "r4-standin-paddle-target", "kind": "learned_mlp",
                  "name": f"paddle2-slow-s{s} (one bat onto a floor ring, SLOW pace)", **STANDIN, "embodiment": "stand-in 3-axis stage + mounted 75 mm paddle",
                  "physics_hz": 2000, "decision_hz": 50, "pace": "slow", "status": "carded_standin",
                  "net": net_info(f"{d}/policy.pt"), "cards": {"eval_1280": {"file": src(f"{d}/eval.json"), **card_lat(f"{d}/eval.json")}},
                  "contact_model": "ball-paddle impacts by the calibrated event law (G3 open for the paddle)"})
    for tier in ("mid", "fast"):
        for s in (0, 1, 2):
            d = f"{CK}/actuator-1/t5/d238564/train/runs/{tier}v3-s{s}"
            c = {"file": src(f"{d}/recard_warm_start_off0_1280.json"), **card_lat(f"{d}/recard_warm_start_off0_1280.json")}
            E.append({"id": f"r4-standin-paddle-target/learned-{tier}v3-s{s}", "skill_id": "r4-standin-paddle-target", "kind": "learned_mlp",
                      "name": f"{tier}v3-s{s} (paddle3, {tier.upper()} pace; carded weights = warm_start.pt)", **STANDIN,
                      "embodiment": "stand-in 3-axis stage + mounted 75 mm paddle", "physics_hz": 2000, "decision_hz": 50, "pace": tier,
                      "status": "carded_standin", "net": net_info(f"{d}/warm_start.pt"), "cards": {"recard_1280": c},
                      "expert_note": "privileged scripted expert " + ("0.974-0.979" if tier == "mid" else "0.998-1.000") + " (MANIFEST.md ## learned_paddle3, training-loop.md 7.11.2)",
                      "contact_model": "event law" + ("; fast tier: the 3-D second-engine check disagrees by > 1 deg on about half the fast impacts (max 3.2 deg)" if tier == "fast" else "")})
    keep = [(0, f"{CK}/jh-l13-dyn-5/t5/e491474/keepup-s0"), (1, f"{CK}/jh-l13-dyn-5/t5/e491474/train/runs/keepup-s1"), (2, f"{CK}/jh-l13-dyn-5/t5/e491474/train/runs/keepup-s2")]
    for s, d in keep:
        E.append({"id": f"r5-standin-keepup/learned-keepup-s{s}", "skill_id": "r5-standin-keepup", "kind": "learned_mlp",
                  "name": f"keepup-s{s} (keep-up, SLOW tier, 20-bounce cap)", **STANDIN, "embodiment": "stand-in 3-axis stage + mounted paddle",
                  "physics_hz": 2000, "decision_hz": 50, "status": "carded_standin_saturated",
                  "net": net_info(f"{d}/policy.pt"), "cards": {"eval_768": {"file": src(f"{d}/eval.json"), **card_lat(f"{d}/eval.json")}},
                  "contact_model": "event law for ball-paddle impacts"})
    wt = [(0, f"{CK}/jh-l13-dyn-5/t7/6ee4709/train/runs/wallta-s0"), (1, f"{CK}/actuator-1/t7/6ee4709/train/runs/wallta-s1"), (2, f"{CK}/actuator-1/t7/6ee4709/train/runs/wallta-s2")]
    for s, d in wt:
        ex = f"{CK}/actuator-1/t8/exp/wallta-s{s}/recard_exact_ex_384.json"
        E.append({"id": f"r6a-standin-wall-rally/learned-wallta-s{s}", "skill_id": "r6a-standin-wall-rally", "kind": "learned_mlp",
                  "name": f"wallta-s{s} (wall rally, SLOW tier, stage travel respected)", **STANDIN, "embodiment": "stand-in 3-axis stage + mounted paddle",
                  "physics_hz": 2000, "decision_hz": 50, "status": "carded_standin",
                  "net": net_info(f"{d}/policy.pt"),
                  "cards": {"learned_exact_384": {"file": src(f"{d}/recard_exact_384.json"), **card_lat(f"{d}/recard_exact_384.json")},
                            "expert_exact_384": {"file": src(ex), **card_lat(ex)}},
                  "in_loop_latency": "wallta-s0 only: normalization + forward median 70.2 us, p99 85.9 us (PyTorch CPU, aarch64 devbox, 1 thread, 825 real ticks; MANIFEST.md ## net STATS)" if s == 0 else None,
                  "frames": src(f"{JH}/scratch/jh-l13-dyn/train7/rec/frames_wallta_s0.png") if s == 0 else None,
                  "plates": src("/data/jane-film/dynamics/plates/MANIFEST.md", "## learned_wallta, ## net"),
                  "contact_model": "event law (paddle); wall bounce on working coefficients, G-WALL open"})
    for s in (0, 1, 2):
        d = f"{CK}/actuator-1/t9/cards/wallbadw-s{s}"
        E.append({"id": f"r6a-standin-wall-rally/learned-wallbadw-s{s}", "skill_id": "r6a-standin-wall-rally", "kind": "learned_mlp",
                  "name": f"wallbadw-s{s} (wall rally RECOVER tier: every 3rd wall rebound perturbed)", **STANDIN,
                  "embodiment": "stand-in 3-axis stage + mounted paddle", "physics_hz": 2000, "decision_hz": 50, "status": "carded_standin_level",
                  "net": net_info(f"{d}/policy.pt"),
                  "cards": {"exact_384": {"file": src(f"{d}/recard_exact_384.json"), **card_lat(f"{d}/recard_exact_384.json")}},
                  "frames": src(f"{JH}/scratch/jh-l13-dyn/train9/rec/frames_wallbadw_s{s}.png")})

    # ---- flat selector block per entry (the fields a harness filters on)
    for e in E:
        sel = {"skill_id": e["skill_id"], "embodiment": e["embodiment"], "evidence_class": e["evidence_class"],
               "target_engine": e["target_engine"], "status": e["status"], "eligible": e["eligible"],
               "kind": e["kind"]}
        if e["kind"] == "learned_mlp":
            b = e["net"]["bench"]["numpy_float64_us"]
            sel["latency_ms"] = {"p50": round(b["p50"] / 1000, 4), "p99": round(b["p99"] / 1000, 4),
                                 "source": "factory bench, numpy float64, 1 thread"}
            sel["rate_hz"] = e["decision_hz"]
            c = next(iter(e["cards"].values()))
            sel["score_0ms"] = (c.get("0ms") or {}).get("trained")
            sel["score_20ms"] = (c.get("20ms") or {}).get("trained")
            sel["params"] = e["net"]["policy_params"]
        else:
            t = e.get("timing", {})
            if "p99_us_median" in t:
                sel["latency_ms"] = {"p50": round(t["p50_us_median"] / 1000, 4), "p99": round(t["p99_us_median"] / 1000, 4),
                                     "source": "PhysX lab-server hook, per-attempt median"}
            sel["rate_hz"] = e["tick_hz"]
            if e["id"].startswith("r1-arm-stop"):
                g = next(iter(e["cards"].values()))
                sel["score_nominal_10ms"] = g["run_score_by_condition"]["nominal"]
                sel["score_0ms"] = g["run_score_by_condition"]["v:lat0"]
                sel["score_20ms"] = g["run_score_by_condition"]["v:lat20"]
                sel["score_kind"] = "T1350 run score (1/2 mean + 1/2 worst-2 of 5 attempts), 24 episodes"
            else:
                m = e["cards"]["mujoco_testbed_reflex3_480Hz"]
                sel["score_0ms"] = m["lob@0ms"]["successes"] / 100; sel["score_20ms"] = m["lob@20ms"]["successes"] / 100
                sel["latency_ms"] = {"p50": round(m["lob@10ms"]["tick_us"]["p50"] / 1000, 4), "p99": round(m["lob@10ms"]["tick_us"]["p99"] / 1000, 4),
                                     "source": "MuJoCo test bed tick, lob 10 ms"}
                sel["score_kind"] = "lob success rate, 100 attempts"
        e["in_jane_library"] = False
        sel["in_jane_library"] = False
        e["select"] = sel

    reg = {
        "schema_version": "factory-registry/1",
        "built_utc": now, "builder": src(f"{JH}/factory/tools/build_registry.py"),
        "evidence_classes": {
            "LAB_ARM_PHYSX_960": "the lab's 6-joint arm in the lab server's PhysX world at 960 Hz (lab-l13 9ddb6bf); the official judgment",
            "LAB_ARM_MUJOCO": "the lab arm's MJCF in MuJoCo (stand-in engine for the lab arm); not a PhysX result",
            "STANDIN_3AXIS_STAGE": "stand-in 3-axis Cartesian stage in MuJoCo; stand-in / internal debug only (the operator ruling 04:45Z Dec 3); never a lab-arm claim",
        },
        "selection_keys": ["skill_id", "embodiment", "target_engine", "latency_ms", "status"],
        "status_values": {
            "verified_physx": "carded and contact-audited in the PhysX 960 Hz lab world; eligible",
            "verified_mujoco_only": "carded and audited on the lab arm in MuJoCo; no PhysX card",
            "reference_only": "privileged reference; never eligible",
            "frozen_reference": "frozen baseline for gates; never eligible",
            "carded_mujoco_awaiting_physx": "learned, carded on the lab arm in MuJoCo; PhysX transfer not done",
            "carded_mujoco_weak": "learned, carded on the lab arm in MuJoCo; too weak to deploy",
            "carded_standin": "learned, carded on the stand-in stage",
            "carded_standin_saturated": "stand-in tier saturated (learned = expert at cap)",
            "carded_standin_level": "stand-in, learned level with the expert (not a learned win)",
        },
        "pick_rule": "filter entries on select.skill_id, select.target_engine, select.status in an allowed set and "
                     "select.eligible == true; among those, prefer the best score at the cell's latency with "
                     "select.latency_ms.p99 under half the tick period. Today only rust:trap@0.4 (r1-arm-stop, physx) "
                     "and rust:cupcatch@0.5 (r2-arm-cup-catch, mujoco only) are eligible. 'eligible' means the entry "
                     "meets this registry's evidence bar; it does NOT mean the entry is in Jane's library or wired "
                     "into her harness: in_jane_library is false for every entry (Jane's harness loads reflexes from "
                     "her own library, reflex_library(jhlib_<sha>), tasks BOARD.md 22:48Z Dec 2; trap04.json calls "
                     "rust:trap@0.4 'a candidate STAND-IN for the gates only ... never scored')",
        "selector_tool": "factory/tools/select.py",
        "schema": "factory/registry.schema.json",
        "entries": E,
    }
    json.dump(reg, open(OUT, "w"), indent=1, default=str)
    print("wrote", OUT, len(E), "entries")


if __name__ == "__main__":
    build()
