#!/usr/bin/env python3
"""A small, real Jane + Hegemon lineage on one machine: the MuJoCo twin on CPU, no GPU, no cloud.

    python scripts/demo.py --offline --preset smoke            # no API key: deterministic stand-ins (CI runs this)
    python scripts/demo.py --preset demo --lanes 6             # live: JANE_LLM_API / _BASE_URL / _API_KEY / _MODEL

The production path end to end, with three transports switched by environment (lineage-map section 5): the hegemon
core (`node <ws>/hegemon/core/cli.ts run|final`) drives this repo's pack (`pack/pack.ts`), which runs
`python -m stage.round` per candidate; every episode is a local MuJoCo process (`JH_LANES=local`,
stage/locallanes.py), the night runs on this machine (`JH_NIGHT_ISOLATION=local`, `JANE_NIGHT_AGENT`), every model call
goes to the endpoint in `JANE_LLM_*` (or the `scripted` stand-ins with --offline), and the Vault seals the held-out set
in a local store (`JH_VAULT_STORE=local:<dir>`).

Steps: preflight -> freeze (Vault draw, the adoption rule written and registered) -> `core run` (gen 0 = the seed,
gen 1 = drafted candidates) -> `core final` (the one held-out touch) -> RUN/ended.json + RUN/DEMO-SUMMARY.md.

Layout: OUT (--out, $JH_DEMO_OUT, default <repo>/runs/demo-<preset>) holds runs/demo-1 (the run dir), vault/ (digests),
vault-store/, libs/, box/, stage/ (slot locks), logs/. A second run into the same OUT needs --resume (continue an
interrupted run) or --fresh (delete it first). Exit 0 only when the run finished and RUN/DEMO-SUMMARY.md is written.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WS = REPO.parent
LINEAGE = "1"                      # the run dir is runs/demo-1: stage/round.py reads the lineage from its name
RUN_NAME = f"demo-{LINEAGE}"
PRESETS = {
    # exam file, drafted candidates, default lanes, seconds budget for the whole run (a hard stop)
    "smoke": {"exam": "pack/exams/demo-smoke.json", "candidates": 1, "lanes": 4, "budget_s": 1500},
    "demo": {"exam": "pack/exams/demo.json", "candidates": 1, "lanes": 6, "budget_s": 3600},
}
PY_MODULES = ("numpy", "scipy", "mujoco", "pxr", "torch", "torchvision", "msgpack", "websockets", "yaml", "PIL", "cv2",
              "trimesh", "OpenGL")
R18 = "resnet18-f37072fd.pth"
R18_SHA256 = "f37072fd47e89c5e827621c5baffa7500819f7896bbacec160b1a16c560e07ec"
SCENE_LOCK = REPO / "sim" / "mujoco" / "scene.sha256"
NODE_MIN = (22, 18)
T0 = time.time()


# ------------------------------------------------------------------------------------------------ small helpers
def say(msg: str) -> None:
    print(f"[demo {time.time() - T0:6.0f}s] {msg}", flush=True)


def die(msg: str, code: int = 2) -> None:
    print(f"demo: {msg}", file=sys.stderr, flush=True)
    sys.exit(code)


def iso(t: float | None = None) -> str:
    return dt.datetime.fromtimestamp(t if t is not None else time.time(), dt.timezone.utc).isoformat(timespec="seconds")


def jload(p: Path, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def jlines(p: Path) -> list[dict]:
    out = []
    try:
        for line in Path(p).read_text().splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    return out


def run(argv: list[str], *, env: dict, log: Path | None = None, timeout: float, cwd: Path = REPO,
        check: bool = True) -> subprocess.CompletedProcess:
    """One bounded child; stdout/stderr to `log` (appended) or captured. Never interactive."""
    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "ab") as f:
            f.write(f"\n$ {' '.join(argv)}\n".encode())
            f.flush()
            p = subprocess.run(argv, env=env, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                               timeout=timeout, start_new_session=True)
    else:
        p = subprocess.run(argv, env=env, cwd=str(cwd), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=timeout, start_new_session=True)
    if check and p.returncode != 0:
        tail = log.read_text()[-3000:] if log is not None else (p.stdout or "")[-1500:] + (p.stderr or "")[-1500:]
        raise RuntimeError(f"{' '.join(argv[:4])} ... exited {p.returncode}\n{tail}")
    return p


def scene_digest(scene: Path) -> str:
    h = hashlib.sha256(scene.read_bytes())
    for f in sorted((scene.parent / "assets").glob("*")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def git_head(d: Path) -> str:
    try:
        p = subprocess.run(["git", "-C", str(d), "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True,
                           timeout=20, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        return p.stdout.strip() or "not a git checkout"
    except (OSError, subprocess.TimeoutExpired):
        return "not a git checkout"


# ------------------------------------------------------------------------------------------------ paths
def find_core(arg: str | None) -> Path:
    for c in (arg, os.environ.get("HEGEMON_CORE"), str(WS / "hegemon" / "core" / "cli.ts"),
              str(Path.home() / "src" / "hegemon" / "core" / "cli.ts")):
        if c and Path(c).is_file():
            return Path(c).resolve()   # the core runs main() only when argv[1] is its real path
    die("no hegemon core: run scripts/setup-workspace.sh (clones it next to this repo) or set HEGEMON_CORE")
    raise AssertionError


def find_lab(arg: str | None) -> Path:
    for c in (arg, os.environ.get("JH_LAB_DIR"), str(WS / "jane-sim-lab")):
        if c and (Path(c) / "learning" / "eval" / "episode.py").is_file():
            return Path(c).resolve()
    die("no lab tree (jane-sim-lab): run scripts/setup-workspace.sh (clones it next to this repo with its "
        "openyam-bench submodule) or set JH_LAB_DIR")
    raise AssertionError


# ------------------------------------------------------------------------------------------------ preflight
def gl_backend() -> str:
    import ctypes.util
    if os.environ.get("MUJOCO_GL"):
        return os.environ["MUJOCO_GL"]
    return "osmesa" if ctypes.util.find_library("OSMesa") else "egl"


GL_CHECK = r'''
import mujoco
m = mujoco.MjModel.from_xml_string("<mujoco><worldbody><light pos='0 0 2'/><geom size='0.1'/></worldbody></mujoco>")
r = mujoco.Renderer(m, 32, 32)
r.enable_depth_rendering()
r.update_scene(mujoco.MjData(m))
assert r.render().shape == (32, 32)
print("GL_OK")
'''


def preflight(a, lab: Path, core: Path, env: dict) -> dict:
    """Everything a run needs, checked before anything is written; returns facts for the summary."""
    facts: dict = {"python": sys.version.split()[0], "machine": platform.machine(), "cpus": os.cpu_count()}
    missing = [m for m in PY_MODULES if importlib.util.find_spec(m) is None]
    if missing:
        die(f"python modules missing: {missing}. Install the demo extra (README Quickstart): "
            "pip install -e '.[demo]' --extra-index-url https://download.pytorch.org/whl/cpu")
    try:
        out = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    m = re.match(r"v(\d+)\.(\d+)", out)
    if not m or (int(m.group(1)), int(m.group(2))) < NODE_MIN:
        die(f"node >= {NODE_MIN[0]}.{NODE_MIN[1]} needed (runs the hegemon core's .ts directly); found {out or 'none'}")
    facts["node"] = out
    if not shutil.which("openssl"):
        die("openssl not found (the Vault seals the held-out set with it): apt-get -y install openssl")
    if not shutil.which("timeout"):
        die("coreutils `timeout` not found (every episode is bounded with it)")
    # the committed MuJoCo station is the pinned one (or JH_MJ_SCENE points at another build on purpose)
    for line in SCENE_LOCK.read_text().splitlines():
        if not line.strip():
            continue
        sha, rel = line.split()
        p = REPO / rel
        if "lab-p4a" in rel and os.environ.get("JH_MJ_SCENE"):
            p = Path(os.environ["JH_MJ_SCENE"])
        if not p.is_file():
            die(f"{p}: missing (the prebuilt MuJoCo station is committed; is this a full checkout?)")
        got = scene_digest(p)
        if got != sha and not os.environ.get("JH_MJ_SCENE"):
            die(f"{rel}: scene sha256 {got[:12]} != pinned {sha[:12]} (sim/mujoco/scene.sha256)")
        facts.setdefault("scene_sha256", got)
    # the lab tree: the episode runner, the robot routine and the bench server (openyam-bench submodule)
    for rel in ("learning/eval/episode.py", "robots/lab_autonomy", "robots/vendor/openyam-bench/openyam_bench"):
        if not (lab / rel).exists():
            die(f"{lab}: no {rel} (jane-sim-lab cloned without --recursive? run scripts/setup-workspace.sh)")
    facts["lab"] = {"path": str(lab), "commit": git_head(lab)}
    facts["core"] = {"path": str(core), "commit": git_head(core.parent.parent)}
    # ResNet-18 weights for the r1 library's hand judge (learning/novel/judges.py reads them next to itself)
    w = lab / "learning" / "novel" / "models" / R18
    if not w.is_file():
        say(f"fetching the ResNet-18 weights ({R18}, sha256-pinned) into ~/.cache/jane-hegemon")
        run(["bash", str(REPO / "scripts" / "fetch_weights.sh"), str(lab)], env=env, timeout=900)
    if hashlib.sha256(w.read_bytes()).hexdigest() != R18_SHA256:
        die(f"{w}: sha256 is not torchvision's IMAGENET1K_V1 resnet18 ({R18_SHA256[:8]}); rerun scripts/fetch_weights.sh")
    # headless rendering (depth cameras)
    p = subprocess.run([sys.executable, "-c", GL_CHECK], env=env, capture_output=True, text=True, timeout=120)
    if "GL_OK" not in p.stdout:
        die(f"MuJoCo cannot render headless with MUJOCO_GL={env['MUJOCO_GL']}: {(p.stderr or '')[-600:]}\n"
            "install software GL (Ubuntu: sudo apt-get -y install libosmesa6 libgl1 libegl1) or set MUJOCO_GL")
    facts["gl"] = env["MUJOCO_GL"]
    if not a.offline:
        for k in ("JANE_LLM_API", "JANE_LLM_MODEL"):
            if not os.environ.get(k):
                die(f"live mode needs {k} (and JANE_LLM_BASE_URL / JANE_LLM_API_KEY); or pass --offline")
        if os.environ["JANE_LLM_API"] not in ("openai", "anthropic"):
            die(f"JANE_LLM_API={os.environ['JANE_LLM_API']!r}: want openai or anthropic (or --offline)")
        facts["llm"] = {"api": os.environ["JANE_LLM_API"], "model": os.environ["JANE_LLM_MODEL"],
                        "base_url": os.environ.get("JANE_LLM_BASE_URL") or "(provider default)"}
        ping = llm_ping(env)
        if ping:
            facts["llm"]["ping"] = ping
    return facts


def llm_ping(env: dict) -> str | None:
    """One small call through the repo's LLM client (jhllm), when this checkout has it: the endpoint answers text."""
    if importlib.util.find_spec("jhllm") is None and not (REPO / "jhllm.py").is_file():
        say("live: no jhllm client in this checkout; the endpoint is first used by the drafter")
        return None
    code = ("import jhllm, json; r = jhllm.ping(); print('PING=' + json.dumps(r))")
    p = subprocess.run([sys.executable, "-c", code], env=env, cwd=str(REPO), capture_output=True, text=True,
                       timeout=180)
    m = re.search(r"^PING=(.*)$", p.stdout or "", re.M)
    if p.returncode != 0 or not m:
        die(f"the LLM endpoint did not answer the preflight ping: {(p.stderr or p.stdout or '')[-400:]}")
    r = json.loads(m.group(1))
    return f"ok ({r.get('latency_ms', '?')} ms)" if isinstance(r, dict) else "ok"


# ------------------------------------------------------------------------------------------------ environment
def child_env(a, out: Path, lab: Path, core: Path, exam: Path, lanes: int) -> dict:
    env = dict(os.environ)
    py = sys.executable
    env.update({
        "JH_EXAM": str(exam), "JH_PYTHON": py, "JH_PLAN_PYTHON": py, "JH_LOCAL_PYTHON": py,
        "JH_LAB_DIR": str(lab), "JH_LAB_COMMIT": "demo",
        "JH_LIBS": str(out / "libs"), "JH_RUNS": str(out / "runs"), "JH_DRIVER_DIR": str(out / "driver"),
        "JH_STAGE_DIR": str(out / "stage"), "FLEET_DIR": str(out / "fleet"),
        "JH_BOX_HOME": str(out / "box"), "JH_CONFORMANCE": "0",
        "JH_HELDOUT_TOKENS": str(out / "vault" / f"lineage-{LINEAGE}.tokens.json"),
        "PRAXIS_PLAN_TIME_SCALE": os.environ.get("PRAXIS_PLAN_TIME_SCALE") or "1",
        "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
        "MUJOCO_GL": gl_backend(), "HEGEMON_CORE": str(core),
        "JH_LANES": "local", "JH_LOCAL_LANES": str(lanes), "JH_LOCAL_REUSE": "1",
        "JH_LOCAL_EPISODE_TIMEOUT_S": os.environ.get("JH_LOCAL_EPISODE_TIMEOUT_S") or "600",
        "JH_MJ_SCENE": os.environ.get("JH_MJ_SCENE") or str(REPO / "orb" / "lab-p4a" / "build" / "mujoco" / "scene.xml"),
        "JH_NIGHT_ISOLATION": "local", "JH_DEMO_NIGHT_MIN": os.environ.get("JH_DEMO_NIGHT_MIN") or "3",
        "JH_VAULT_STORE": f"local:{out / 'vault-store'}", "JH_VAULT_DIGESTS": str(out / "vault"),
        "GIT_TERMINAL_PROMPT": "0", "PYTHONUNBUFFERED": "1",
        "PATH": os.pathsep.join([str(Path(py).parent), env.get("PATH", "")]),
    })
    env["PYOPENGL_PLATFORM"] = os.environ.get("PYOPENGL_PLATFORM") or env["MUJOCO_GL"]
    for k in ("JH_FAKE", "JH_FAKE_VAULT"):
        env.pop(k, None)   # the demo is the real path: no synthetic rows, no stand-in night or Vault
    if a.offline:
        # docs/reference/llm-config.md: the scripted client (Jane realtime, the night preflight) and the scripted night
        # agent; the drafter is the pack's scripted draft (--drafter scripted)
        env.update({"JANE_LLM_API": "scripted", "JANE_NIGHT_AGENT": "scripted", "HEGEMON_LLM_API": "scripted",
                    "JH_VAULT_SEED": os.environ.get("JH_VAULT_SEED") or "20261213"})
        for k in ("JANE_LLM_API_KEY", "HEGEMON_LLM_API_KEY", "JH_GATEWAY_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
            env.pop(k, None)   # offline means no key reaches any child
    else:
        env["JANE_NIGHT_AGENT"] = os.environ.get("JANE_NIGHT_AGENT") or "builtin"
    return env


# ------------------------------------------------------------------------------------------------ freeze
def exam_digest(core: Path, env: dict) -> str:
    p = run(["node", str(core), "domains", "--pack", str(REPO / "pack")], env=env, timeout=180)
    m = re.search(r"^pack jane: exam ([0-9a-f]+) ", p.stdout, re.M)
    if not m:
        raise RuntimeError(f"no exam digest in `core domains`: {p.stdout[-500:]}")
    return m.group(1)


def freeze(a, out: Path, rd: Path, exam_path: Path, core: Path, lab: Path, env: dict, logs: Path) -> dict:
    """The Vault draws and seals the held-out set (one token per dev scenario, the exam's reps), then the adoption rule
    is written into the run dir and registered, before gen 0 (scripts/freeze.sh's steps 1, 2 and 4, locally)."""
    exam = json.loads(exam_path.read_text())
    vd = out / "vault"
    tokens = vd / f"lineage-{LINEAGE}.tokens.json"
    py = sys.executable
    if not tokens.is_file():
        scen = vd / "heldout-scenarios.txt"
        vd.mkdir(parents=True, exist_ok=True)
        scen.write_text("\n".join(f"{exam['task']}/{c}/{p}" for c in exam["conditions"] for p in exam["profiles"]) + "\n")
        run([py, "-m", "vault", "draw", "--lineage", LINEAGE, "--scenarios", str(scen), "--reps", str(exam["reps"])],
            env=env, log=logs / "freeze.log", timeout=300)
    run([py, "-m", "vault", "verify", "--lineage", LINEAGE], env=env, log=logs / "freeze.log", timeout=300)
    d = jload(vd / f"lineage-{LINEAGE}.json")
    tok = jload(tokens)
    rule = rd / "ADOPTION-RULE.md"
    if not rule.is_file():
        rd.mkdir(parents=True, exist_ok=True)
        fill = {"REGISTERED_AT": iso(), "PRESET": a.preset, "MODE": "offline" if a.offline else "live",
                "EXAM_DIGEST": exam_digest(core, env), "EXAM_FILE": str(exam_path.relative_to(REPO)),
                "VAULT_DIGEST": d["plaintext_sha256"][:16] + "/" + d["ciphertext_sha256"][:16],
                "HELDOUT_TOKENS": str(len(tok["tokens"])), "HELDOUT_REPS": str(tok["reps"]),
                "REPO_COMMIT": git_head(REPO), "CORE_COMMIT": git_head(core.parent.parent)}
        t = (REPO / "demo" / "ADOPTION-RULE.demo.md").read_text()
        for k, v in fill.items():
            t = t.replace("{{" + k + "}}", v)
        if "{{" in t:
            raise RuntimeError(f"unfilled placeholder in the demo rule: {re.findall(r'{{[A-Z_]+}}', t)}")
        tmp = rule.with_suffix(".md.tmp")
        tmp.write_text(t)
        old = time.time() - 2   # the rule's mtime is its registration: strictly before the Vault records it
        os.utime(tmp, (old, old))
        tmp.rename(rule)
    sha = hashlib.sha256(rule.read_bytes()).hexdigest()
    if not any(r.get("sha256") == sha and Path(r.get("run", "")).resolve() == rd.resolve()
               for r in d.get("rule_registrations") or []):
        run([py, "-m", "vault", "register-rule", "--lineage", LINEAGE, "--rule", str(rule)], env=env,
            log=logs / "freeze.log", timeout=300)
    return {"tokens": len(tok["tokens"]), "reps": tok["reps"], "rule_sha256": sha}


# ------------------------------------------------------------------------------------------------ the lineage
def core_run(a, rd: Path, core: Path, env: dict, logs: Path, budget_end: float) -> dict:
    argv = ["node", str(core), "run", "--pack", str(REPO / "pack"), "--domain", "harness", "--out", str(rd),
            "--generations", "1", "--candidates", str(a.candidates), "--bar", "1.01"]
    drafter = "scripted" if a.offline else None
    res = {"drafter": drafter or os.environ.get("HEGEMON_LLM_API") or os.environ.get("JANE_LLM_API")}
    left = max(60.0, budget_end - time.time())
    p = run(argv + (["--drafter", drafter] if drafter else []), env=env, log=logs / "core-run.log", timeout=left,
            check=False)
    if p.returncode != 0 and not a.offline:
        tail = (logs / "core-run.log").read_text()[-4000:]
        if re.search(r"authoring failed closed|draft(ing)? failed|drafter", tail, re.I):
            say("live drafter failed validation; gen 1 drafted by the scripted drafter instead (see DEMO-SUMMARY.md)")
            res["drafter_fallback"] = "scripted (the live drafter's candidates failed validation)"
            p = run(argv + ["--drafter", "scripted"], env=env, log=logs / "core-run.log",
                    timeout=max(60.0, budget_end - time.time()), check=False)
    if p.returncode != 0:
        raise RuntimeError(f"core run exited {p.returncode}; see {logs / 'core-run.log'}:\n"
                           + (logs / "core-run.log").read_text()[-3000:])
    return res


def core_final(rd: Path, core: Path, env: dict, logs: Path, budget_end: float) -> None:
    if (rd / "final.json").is_file():
        return
    run(["node", str(core), "final", "--pack", str(REPO / "pack"), "--domain", "harness", "--out", str(rd)], env=env,
        log=logs / "core-final.log", timeout=max(60.0, budget_end - time.time()))


# ------------------------------------------------------------------------------------------------ summary
def rows_of(rd: Path) -> list[dict]:
    """Every arm's rows (rounds/*/arms/*.json and shared/*.json), tagged with the arm file."""
    out = []
    for f in sorted(rd.glob("rounds/*/arms/*.json")) + sorted(rd.glob("shared/*.json")):
        rows = jload(f, [])
        if isinstance(rows, list):
            out += [{**r, "_arm": str(f.relative_to(rd))} for r in rows if isinstance(r, dict)]
    return out


def summarize(a, rd: Path, facts: dict, phases: dict, frz: dict, cr: dict, wall_s: float) -> str:
    st = jload(rd / "state.json", {})
    fin = jload(rd / "final.json", {})
    ev = jlines(rd / "events.jsonl")
    shifts = [e for e in ev if e.get("event") == "shift-scored"]
    valid = [e for e in shifts if e.get("valid")]
    inv = [e for e in shifts if not e.get("valid")]
    nights = []
    for nj in sorted(rd.glob("rounds/*/night/night.json")) + sorted(rd.glob("rounds/*/night-n*/night/night.json")):
        n = jload(nj, {})
        nights.append((nj.relative_to(rd).parts[1], n))
    L = [f"# Demo lineage: {rd.name} (preset `{a.preset}`, {'offline' if a.offline else 'live'})", ""]
    L.append(f"Finished {iso()} in **{wall_s / 60:.1f} min** on {facts.get('cpus')} CPUs ({facts.get('machine')}, "
             f"python {facts.get('python')}, node {facts.get('node')}), {a.lanes} local lanes, MuJoCo GL "
             f"`{facts.get('gl')}`. Scene `{str(facts.get('scene_sha256'))[:12]}`, lab `{facts['lab']['commit']}`, "
             f"hegemon core `{facts['core']['commit']}`, this repo `{git_head(REPO)}`.")
    L.append("")
    L.append("## Phases")
    L.append("")
    L.append("| phase | wall |")
    L.append("|---|---|")
    for k, v in phases.items():
        L.append(f"| {k} | {v / 60:.1f} min |")
    L.append("")
    L.append("## The lineage")
    L.append("")
    seed_id = (st.get("seed") or {}).get("id")
    champ = (st.get("champion") or {}).get("id")
    L.append(f"- Generations: {st.get('gen')} after the seed; candidates drafted per generation: {a.candidates} "
             f"(drafter `{cr.get('drafter')}`{'; ' + cr['drafter_fallback'] if cr.get('drafter_fallback') else ''}).")
    L.append(f"- Champion at the end: `{champ}` ({'the seed' if champ == seed_id else 'a promoted candidate'}); "
             f"promotions: {len(st.get('promotions') or [])}.")
    dev = jload(rd / "evals" / "g0-dev.json", []) or []
    gd = jload(rd / "evals" / "g0-guard.json", []) or []
    L.append(f"- Seed (gen 0): dev {sum(r.get('score', 0) for r in dev if r.get('valid')):g}/{len(dev)} cells succeeded "
             f"(L2 off), guard {sum(r.get('score', 0) for r in gd if r.get('valid')):g}/{len(gd)}.")
    L.append("")
    L.append("| gen | candidate | label | objective cand vs champ | lower bound (90 %) | promoted | why not |")
    L.append("|---|---|---|---|---|---|---|")
    for rec_p in sorted(rd.glob("gens/gen-*/record.json"), key=lambda p: int(p.parent.name.split("-")[1])):
        rec = jload(rec_p, {})
        for c in rec.get("candidates") or []:
            o = (c.get("compare") or {}).get("objective") or {}
            L.append(f"| {rec.get('gen')} | `{c.get('id')}` | {c.get('label', '')} | {o.get('cand')} vs {o.get('champ')} | "
                     f"{o.get('lower')} | {'yes' if c.get('passed') else 'no'} | "
                     f"{'; '.join(c.get('gate') or []) or '-'} |")
    L.append("")
    L.append("## Final (the one held-out touch)")
    L.append("")
    if fin:
        L.append(f"- Adopt: **{fin.get('adopt')}** (champion `{fin.get('champion') or champ}` against the seed).")
        crit = fin.get("criteria") or fin.get("checks") or {}
        if isinstance(crit, dict) and crit:
            L.append("")
            L.append("| criterion | holds | detail |")
            L.append("|---|---|---|")
            for k, v in crit.items():
                ok = v.get("pass", v.get("ok")) if isinstance(v, dict) else v
                det = str(v.get("detail", "")).replace("|", "/") if isinstance(v, dict) else ""
                L.append(f"| {k} | {ok} | {det} |")
            L.append("")
        held = [r for r in rows_of(rd) if "heldout" in r["_arm"]]
        if held:
            L.append(f"- Held-out cells run: {len(held)} ({sum(1 for r in held if r.get('valid'))} valid), the champion's "
                     "and the seed's.")
    else:
        L.append("- No final.json (the final did not run).")
    L.append("")
    L.append("## Episodes, Jane and the nights")
    L.append("")
    reused = [e for e in shifts if e.get("reused_from")]
    L.append(f"- MuJoCo episodes scored: {len(shifts)} ({len(valid)} valid, {len(inv)} invalid"
             + (f": {', '.join(sorted({str(e.get('invalid_reason'))[:60] for e in inv}))}" if inv else "") + ")"
             + (f"; {len(reused)} of them served from an identical episode that already ran (same seed, library, "
                "harness and L2 mode: deterministic on one machine; JH_LOCAL_REUSE)" if reused else "") + ".")
    wall = sorted(float(e.get("wall_s") or 0) for e in valid if e.get("wall_s") and not e.get("reused_from"))
    if wall:
        L.append(f"- Episode wall time: median {wall[len(wall) // 2]:.0f} s, max {wall[-1]:.0f} s "
                 "(mostly the scripted routine's motion planning; physics is ~1 s).")
    rt = sum(int(e.get("realtime_calls") or 0) for e in shifts)
    ok = sum(int(e.get("jane_ok") or 0) for e in shifts)
    L.append(f"- Jane realtime calls during L2-on shifts: {rt} ({ok} answered). On MuJoCo Jane gets text only, no "
             "camera frames (a demo deviation: production runs L2-on cells on Isaac).")
    agent = os.environ.get("JANE_NIGHT_AGENT") or ("scripted" if a.offline else "builtin")
    for cand, n in nights:
        tests = n.get("tests") if isinstance(n.get("tests"), dict) else {}
        reh = n.get("rehearsal") if isinstance(n.get("rehearsal"), dict) else {}
        gate = "passed" if tests.get("ok") else ("failed" if tests else "not run (no library version written)")
        L.append(f"- Night of `{cand}` ({agent} agent): code gate {gate}, "
                 f"rehearsal wins {reh.get('wins', '-')} / losses {reh.get('losses', '-')}, "
                 f"{'shipped' if n.get('shipped') else 'not shipped'}"
                 + (f" ({n.get('ship_reason')})" if n.get("ship_reason") and n.get("ship_reason") != "ok" else "")
                 + (f" as {n.get('version_out')}" if n.get("shipped") and n.get("version_out") else "")
                 + f"; {n.get('wall_s')} s, usd {n.get('usd')}.")
    L.append("")
    L.append("## What this means")
    L.append("")
    L.append("Every number above came from the production code path: the hegemon core drafted and gated candidates, "
             "the Jane pack ran each candidate's day, night and dev arms, and every cell was a real MuJoCo episode of "
             "the robot's scripted routine with Jane's r1 library as its fast layer. A demo exam has a handful of "
             "cells, so the 90 % lower bound rarely clears 0: \"not promoted\" and \"not adopted\" are the expected "
             "outcomes, and the rule was not loosened to force a win.")
    L.append("")
    L.append(f"Run dir: `{rd}`. Held-out: {frz.get('tokens')} sealed token(s) × {frz.get('reps')} rep(s), rule sha256 "
             f"`{str(frz.get('rule_sha256'))[:16]}`. Check the structure with `python scripts/demo_check.py {rd}`.")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------------------------------------ main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true", help="no API key: scripted stand-ins for every model (CI)")
    ap.add_argument("--preset", choices=sorted(PRESETS), default="smoke")
    ap.add_argument("--lanes", type=int, default=None, help="MuJoCo episodes at once (default: the preset's, at most "
                                                            "the CPU count)")
    ap.add_argument("--candidates", type=int, default=None, help="candidates drafted in gen 1 (default: the preset's)")
    ap.add_argument("--out", default=None, help="output dir (default: $JH_DEMO_OUT, else <repo>/runs/demo-<preset>)")
    ap.add_argument("--resume", action="store_true", help="continue an interrupted run in --out")
    ap.add_argument("--fresh", action="store_true", help="delete --out first")
    ap.add_argument("--lab", default=None, help="the jane-sim-lab checkout (default: $JH_LAB_DIR, else ../jane-sim-lab)")
    ap.add_argument("--core", default=None, help="hegemon core/cli.ts (default: $HEGEMON_CORE, else ../hegemon)")
    ap.add_argument("--skip-final", action="store_true", help="stop after gen 1 (no held-out touch)")
    a = ap.parse_args(argv)
    pr = PRESETS[a.preset]
    a.lanes = max(1, a.lanes or min(pr["lanes"], os.cpu_count() or 1))
    a.candidates = a.candidates or pr["candidates"]
    exam_path = REPO / pr["exam"]
    if not exam_path.is_file():
        die(f"{exam_path}: no such exam (preset {a.preset})")
    out = Path(a.out or os.environ.get("JH_DEMO_OUT") or REPO / "runs" / f"demo-{a.preset}").resolve()
    rd = out / "runs" / RUN_NAME
    if out.exists() and any(out.iterdir()):
        if a.fresh:
            shutil.rmtree(out)
        elif not a.resume:
            die(f"{out} holds an earlier demo run: pass --resume to continue it or --fresh to start over")
    if a.resume and (rd / "ended.json").is_file() and (rd / "DEMO-SUMMARY.md").is_file():
        print((rd / "DEMO-SUMMARY.md").read_text())
        say(f"already finished: {rd}")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    logs = out / "logs"
    core, lab = find_core(a.core), find_lab(a.lab)
    env = child_env(a, out, lab, core, exam_path, a.lanes)
    say(f"preset {a.preset} ({'offline' if a.offline else 'live'}), {a.lanes} lanes, {a.candidates} candidate(s); "
        f"out {out}")
    t = time.time()
    facts = preflight(a, lab, core, env)
    phases = {"preflight": time.time() - t}
    budget_end = T0 + float(os.environ.get("JH_DEMO_BUDGET_S") or pr["budget_s"])
    try:
        t = time.time()
        say("freeze: the Vault draws and seals the held-out set; the adoption rule is registered")
        frz = freeze(a, out, rd, exam_path, core, lab, env, logs)
        phases["freeze"] = time.time() - t
        t = time.time()
        say(f"core run: gen 0 (the seed) and gen 1 ({a.candidates} drafted candidate(s)); log {logs / 'core-run.log'}")
        cr = core_run(a, rd, core, env, logs, budget_end)
        phases["gen 0 + gen 1 (core run)"] = time.time() - t
        if not a.skip_final:
            t = time.time()
            say(f"core final: champion and seed on held-out; log {logs / 'core-final.log'}")
            core_final(rd, core, env, logs, budget_end)
            phases["final (core final)"] = time.time() - t
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        say(f"FAILED: {str(e)[:3000]}")
        (out / "FAILED").write_text(f"{iso()} {e}\n")
        return 1
    wall = time.time() - T0
    summary = summarize(a, rd, facts, phases, frz, cr, wall)
    (rd / "DEMO-SUMMARY.md").write_text(summary)
    st = jload(rd / "state.json", {})
    fin = jload(rd / "final.json", {})
    ended = {"ts": iso(), "wall_s": round(wall, 1), "preset": a.preset, "mode": "offline" if a.offline else "live",
             "lanes": a.lanes, "candidates": a.candidates, "gen": st.get("gen"),
             "champion": (st.get("champion") or {}).get("id"), "seed": (st.get("seed") or {}).get("id"),
             "adopt": fin.get("adopt") if fin else None, "final": bool(fin), "skip_final": a.skip_final,
             "phases_s": {k: round(v, 1) for k, v in phases.items()}, "facts": facts,
             "night": env.get("JANE_NIGHT_AGENT"), "llm": env.get("JANE_LLM_API")}
    (rd / "ended.json").write_text(json.dumps(ended, indent=1) + "\n")
    print(summary)
    say(f"done in {wall / 60:.1f} min: {rd / 'DEMO-SUMMARY.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
