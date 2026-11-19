#!/usr/bin/env python3
"""A lineage's Rust seed library (D56, W6): assembled from one jane-lib commit, built and gated by the night's own code
gate (night/jlbuild.py), checked on an x86_64 lane box, recorded, and handed to the lineage driver as a seed override.

    python3 scripts/jlseed.py check    --sha SHA [--repo DIR]                     the Veil preparation alone
    python3 scripts/jlseed.py build    --sha SHA --library generic-rs|r1-rs|hybrid-rs [--repo DIR] [--logs DIR] [--exam EXAM]
                                       [--backbone FILE] [--box i-... [--prepare]] [--out-root DIR] [--force]
    python3 scripts/jlseed.py verify   --seed DIR --box i-... [--logs DIR] [--prepare]  install + import + replay
    python3 scripts/jlseed.py override --lineage N --seed DIR --by WHO [--label T] [--desc T]

`build` writes, under --out-root (default /data/jane-hegemon/libs):

    jl-seed-<sha8>-<library>/          the library dir (what the lineage copies into RUN/seed-library):
        library/__init__.py, library/r1.py      the loader (r1.py: the slot the robot's supervisor loads), and for
                                                generic-rs and hybrid-rs bridge.py + test_library.py, as jane-lib's
                                                assemble does (hybrid-rs, D78: r1-rs for the round-1 port's own
                                                procedure, generic-rs for every other, dispatched in make(sup))
        library/jane_lib.abi3.so, build.json    the x86_64 abi3 module and its manifest, written ONLY by the code gate
        models/                                 the checker: the head json + resnet18.safetensors, each by sha256
                                                (hybrid-rs: the head as hand.json and hand_r1.json, the same file)
        rust/                                   the cargo workspace: jane-lib minus EXCLUDE (ops, tools, python, docs,
                                                scripts, models, the repo's CI and agent files)
    jl-seed-<sha8>-<library>.json      the manifest (jane-lib sha and whether origin has it, the library, the build id,
                                       the module's sha256, the checkpoints' sha256, the gate's results, the box check)
    jl-seed-<sha8>-<library>.harness/  the harness patch: skills/crystallizer/{SKILL.md, recipe.json} = this checkout's
                                       jane/skills/crystallizer/rust/ (the Rust crystallizer skill)

The library is refused, with the reason, when the jane-lib tree fails the night's Veil runtime preparation (the words
night/jlbuild.py stage_runtime and the night's library lint refuse: a line Jane's copy would redact does not build), or
when its own lint settings (clippy.toml, [workspace.lints]) drift from the lab's clippy profile (jlbuild profile_drift).
The gate's replay runs on TRAIN shift logs only (default: a lineage-3 night's own copy of its day shifts).
Every command is bounded; the box is one of OUR fleet boxes (stage.box.own_box); nothing here starts or stops boxes.
docs/operations/lineages.md "Seeding a lineage on the Rust library".
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
LIBS = Path(os.environ.get("JH_LIBS", str(ROOT / "libs")))
JANE_LIB = Path(os.environ.get("JH_JANE_LIB", str(ROOT / "jlib-cache" / "seed" / "jane-lib")))
BACKBONE = Path(os.environ.get("JH_BACKBONE", str(ROOT / "jlib-cache" / "models-r1" / "resnet18.safetensors")))
FLOOR = Path(os.environ.get("JH_FLOOR_ROOT", "/data/floor"))
TRAIN_LOGS = ROOT / "runs" / "lineage-3" / "rounds" / "g0-jane-harness-seed" / "night" / "workspace" / "shiftlogs"
RUST_SKILL = REPO / "jane" / "skills" / "crystallizer" / "rust"
LIBRARIES = ("generic-rs", "r1-rs", "hybrid-rs")
FORMAT = "jl-seed-1"
# jane-lib paths that never go into a library's rust/: the repo's operations, tools, the Python reference build, docs,
# scripts, the checker files (they go to models/), its CI and its developer-agent notes
EXCLUDE = (".git", ".github", ".woodpecker", ".gitignore", "CLAUDE.md", "AGENTS.md", "ops", "tools", "python", "docs",
           "scripts", "models", "target", "dist", "out")
GATE_TIMEOUT_S = 3600


class Refused(Exception):
    """The jane-lib tree (or the seed) cannot be a lineage's seed; the message says why."""


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} jlseed: {msg}", flush=True)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def files_sha_full(d: Path) -> str:
    """stage/round.py files_sha (every library sha in events, the driver's seed check), all 64 characters."""
    h = hashlib.sha256()
    for p in sorted(x for x in Path(d).rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def run(argv: list[str], timeout: float, cwd: Path | None = None, env: dict | None = None,
        log_to: Path | None = None) -> subprocess.CompletedProcess:
    """A bounded, non-interactive command (stdin closed, git never prompts)."""
    e = {**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})}
    try:
        r = subprocess.run(["timeout", "--kill-after=30", str(int(timeout)), *argv], cwd=cwd, env=e, text=True,
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout + 90)
    except subprocess.TimeoutExpired as x:
        r = subprocess.CompletedProcess(argv, 124, x.stdout or "", x.stderr or "timed out")
    if log_to is not None:
        log_to.parent.mkdir(parents=True, exist_ok=True)
        with open(log_to, "a") as f:
            f.write(f"$ {shlex.join(argv)}\n{r.stdout}{r.stderr}[rc {r.returncode}]\n")
    return r


def lineages_module():
    spec = importlib.util.spec_from_file_location("jh_lineages", REPO / "scripts" / "lineages.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ------------------------------------------------------------------------------------------------ the jane-lib commit
def resolve(repo: Path, sha: str, fetch: bool = True) -> dict:
    """{sha (full), on_origin (an origin branch contains it), branches} for a commit of the jane-lib clone."""
    if fetch:
        run(["git", "-C", str(repo), "fetch", "-q", "origin"], 180)
    r = run(["git", "-C", str(repo), "rev-parse", "--verify", f"{sha}^{{commit}}"], 30)
    if r.returncode:
        raise Refused(f"{sha} is not a commit of {repo}: {r.stderr.strip()[-200:]}")
    full = r.stdout.strip()
    br = run(["git", "-C", str(repo), "branch", "-r", "--contains", full], 60)
    branches = sorted(b.strip() for b in br.stdout.splitlines() if b.strip() and "->" not in b)
    subject = run(["git", "-C", str(repo), "log", "-1", "--format=%s", full], 30).stdout.strip()
    return {"repo": str(repo), "sha": full, "on_origin": bool(branches), "branches": branches,
            "on_origin_main": "origin/main" in branches, "subject": subject[:300]}


def export_tree(repo: Path, sha: str, dst: Path) -> Path:
    """The commit's files (git archive: tracked files only, no .git, no build output) into dst."""
    dst.mkdir(parents=True, exist_ok=True)
    tar = dst.parent / f".{dst.name}.tar"
    r = run(["git", "-C", str(repo), "archive", "--format=tar", "-o", str(tar), sha], 300)
    if r.returncode:
        raise Refused(f"git archive {sha}: {r.stderr.strip()[-300:]}")
    r = run(["tar", "-xf", str(tar), "-C", str(dst)], 300)
    tar.unlink(missing_ok=True)
    if r.returncode:
        raise Refused(f"tar -x of {sha}: {r.stderr.strip()[-300:]}")
    return dst


# ------------------------------------------------------------------------------------------------ assembly
def backbone_sha(tree: Path) -> str:
    """The checker backbone's sha256 as the jane-lib commit pins it (ops/fetch-backbone.py OUT_SHA256, else
    jl-r1/package/assemble.py BACKBONE_SHA256)."""
    for rel, name in (("ops/fetch-backbone.py", "OUT_SHA256"), ("jl-r1/package/assemble.py", "BACKBONE_SHA256")):
        p = tree / rel
        if p.is_file():
            m = re.search(rf'(?m)^{name}\s*=\s*"([0-9a-f]{{64}})"', p.read_text(errors="replace"))
            if m:
                return m.group(1)
    raise Refused("the jane-lib commit pins no backbone sha256 (ops/fetch-backbone.py OUT_SHA256)")


def loader_files(tree: Path, library: str) -> dict[str, Path]:
    """library/<name> -> source file in the jane-lib tree, as jane-lib's own assemble scripts lay a package out."""
    if library == "r1-rs":
        out = {"r1.py": tree / "jl-r1" / "package" / "r1.py"}
    elif library in ("generic-rs", "hybrid-rs"):
        loader = "generic_rs.py" if library == "generic-rs" else "hybrid_rs.py"
        out = {"r1.py": tree / "python" / "package" / loader,   # r1.py: the slot the supervisor loads
               "bridge.py": tree / "python" / "bridge.py",
               "test_library.py": tree / "python" / "package" / "test_library.py"}
    else:
        raise Refused(f"unknown library {library!r} (one of {', '.join(LIBRARIES)})")
    miss = [str(p.relative_to(tree)) for p in out.values() if not p.is_file()]
    if miss:
        raise Refused(f"the jane-lib commit has no {', '.join(miss)} (the {library} loader)")
    return out


def model_files(tree: Path, library: str, backbone: Path) -> dict[str, Path]:
    """models/<name> -> source: the head json (hand_r1.json; generic-rs names it hand.json; hybrid-rs carries it under
    both names, one for each library it holds) and the backbone."""
    head = tree / "models" / "hand_r1.json"
    if not head.is_file():
        raise Refused("the jane-lib commit has no models/hand_r1.json (the checker head)")
    if not backbone.is_file():
        raise Refused(f"no backbone file {backbone} (jane-lib ops/fetch-backbone.py makes it)")
    want = backbone_sha(tree)
    got = sha256_file(backbone)
    if got != want:
        raise Refused(f"{backbone}: sha256 {got}, the jane-lib commit pins {want}")
    heads = {"generic-rs": ("hand.json",), "r1-rs": ("hand_r1.json",), "hybrid-rs": ("hand.json", "hand_r1.json")}
    return {**{name: head for name in heads[library]}, "resnet18.safetensors": backbone}


def assemble(tree: Path, library: str, backbone: Path, dst: Path) -> dict:
    """The library dir (no built module yet: the code gate builds and installs it). -> what went where."""
    if not (tree / "Cargo.toml").is_file() or not (tree / "Cargo.lock").is_file():
        raise Refused("the jane-lib commit has no Cargo.toml + Cargo.lock at its root (the workspace)")
    loaders, models = loader_files(tree, library), model_files(tree, library, backbone)
    if dst.exists():
        shutil.rmtree(dst)
    (dst / "library").mkdir(parents=True)
    (dst / "models").mkdir()
    (dst / "library" / "__init__.py").write_text("")
    for name, src in loaders.items():
        shutil.copyfile(src, dst / "library" / name)
    for name, src in models.items():
        shutil.copyfile(src, dst / "models" / name)
    shutil.copytree(tree, dst / "rust", ignore=lambda d, names: [n for n in names if Path(d) == tree and n in EXCLUDE
                                                                  or n in ("target", "__pycache__") or n.endswith(".so")])
    excluded = sorted(n for n in os.listdir(tree) if n in EXCLUDE)
    return {"loaders": {f"library/{k}": str(v.relative_to(tree)) for k, v in loaders.items()},
            "models": {f"models/{k}": sha256_file(dst / "models" / k) for k in models},
            "excluded": excluded}


def veil_problems(lib: Path) -> dict[str, list[str]]:
    """The night's Veil runtime preparation on a library dir: the Rust sources and toml files (night/jlbuild.py
    lint_rust, what stage_runtime refuses) and every .py/.md/.json/.txt (night/run.py lint_tree, the night's library
    lint). {path: [words]}; empty = Jane's copy needs no redaction."""
    from night import jlbuild as JL
    from night import run as NR
    out = dict(NR.lint_tree(lib))
    out.update(JL.lint_rust(lib))
    return out


def refuse_veil(bad: dict) -> None:
    if bad:
        lines = "; ".join(f"{p}: {', '.join(w)}" for p, w in sorted(bad.items()))
        raise Refused("the jane-lib tree fails the Veil runtime preparation (night/jlbuild.py stage_runtime refuses it: "
                      "Jane's copy would have these lines redacted and the workspace would not build): " + lines)


def refuse_drift(lib: Path, key: dict) -> None:
    """D56: the workspace's own lint settings must be the lab's clippy profile (night/jlbuild.py profile_drift), or
    the lab gate and the library's CI would pass and fail different code."""
    from night import jlbuild as JL
    drift = JL.profile_drift(lib / "rust", key["clippy"])
    if drift:
        raise Refused(f"the jane-lib workspace's lint settings drift from the lab's clippy profile {key['clippy']} "
                      f"(night/jlbuild.py CLIPPY_PROFILES; the two must agree): " + "; ".join(drift))


def harness_patch(dst: Path) -> dict:
    """The Rust crystallizer skill (this checkout's jane/skills/crystallizer/rust/) as the seed's harness patch."""
    from night import jlbuild as JL
    sk = RUST_SKILL / "SKILL.md"
    if not JL.is_rust_skill(sk.read_text()):
        raise Refused(f"{sk} is not the Rust crystallizer skill (front matter `library: rust`)")
    out = {}
    for f in ("SKILL.md", "recipe.json"):
        p = dst / "skills" / "crystallizer" / f
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(RUST_SKILL / f, p)
        out[f"skills/crystallizer/{f}"] = {"path": str(p), "sha256": sha256_file(p)}
    json.loads((dst / "skills" / "crystallizer" / "recipe.json").read_text())
    return out


def key_exam(exam: Path | None, dst: Path) -> tuple[dict, Path]:
    """The exam key (night.library) the seed is built for, and a file night.jlbuild reads it from."""
    from night import jlbuild as JL
    k = {"lang": "rust"}
    if exam is not None:
        k = ((json.loads(Path(exam).read_text()).get("night") or {}).get("library")) or k
    key = JL.check_key(k)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps({"_doc": "jlseed: the night.library key the seed is built for", "night": {"library": key}},
                              indent=1) + "\n")
    return key, dst


# ------------------------------------------------------------------------------------------------ the code gate
def gate(lib: Path, logs: Path, exam_file: Path, work: Path, log_to: Path) -> dict:
    """night.jlbuild stage (the runtime: toolchain, vendored crates, warm cache; the Veil check) then gate --install
    (build x86_64, clippy at the key's profile, replay on the train logs) on the library dir. -> the gate's record."""
    py = sys.executable
    t0 = time.time()
    r = run([py, "-m", "night.jlbuild", "stage", "--seed", str(lib), "--exam", str(exam_file)], GATE_TIMEOUT_S,
            cwd=REPO, log_to=log_to)
    stage_s = round(time.time() - t0, 1)
    if r.returncode:
        raise Refused(f"night.jlbuild stage failed (rc {r.returncode}): {(r.stderr or r.stdout).strip()[-800:]}")
    rt = None
    for line in r.stdout.splitlines()[::-1]:
        if line.startswith("{") and '"runtime"' in line:
            rt = json.loads(line).get("runtime")
            break
    t1 = time.time()
    r = run([py, "-m", "night.jlbuild", "gate", "--lib", str(lib), "--logs", str(logs), "--out", str(work), "--exam",
             str(exam_file), "--install"], GATE_TIMEOUT_S, cwd=REPO, log_to=log_to)
    gate_s = round(time.time() - t1, 1)
    gj = work / "gate.json"
    res = json.loads(gj.read_text()) if gj.is_file() else {"ok": False, "failed": None,
                                                         "text": (r.stderr or r.stdout).strip()[-800:]}
    run(["sudo", "-n", "rm", "-rf", "--one-file-system", str(work)], 600)
    keep = ("ok", "failed", "text", "steps", "wall_s", "module", "glibc_max", "pyo3_features", "replay",
            "sources_sha256", "error")
    return {**{k: res.get(k) for k in keep}, "rc": r.returncode, "runtime": rt, "stage_s": stage_s, "gate_s": gate_s}


# ------------------------------------------------------------------------------------------------ the box check
BOX_CHECK = r'''import importlib, json, pathlib, platform, re, sys, types
sys.path.insert(0, sys.argv[1])
pkg = sys.argv[2]
ks = sorted(int(x.group(1)) for p in (pathlib.Path(sys.argv[1]) / pkg / "library").glob("r*.py")
            if (x := re.fullmatch(r"r(\d+)\.py", p.name)))
m = importlib.import_module(pkg + ".library.r" + str(ks[-1]))   # the newest loader, as the supervisor loads it
sup = types.SimpleNamespace(ccfg={"l2": "off"}, stask=None, bench=None, task="bench-check", cfg={})
lib = m.make(sup)
out = {"machine": platform.machine(), "python": sys.version.split()[0], "loader": "r" + str(ks[-1]),
       "version": getattr(lib, "version", None)}
answers = []
for reason in ("item not seen at the pick spot by the pole camera", "something nobody wrote down"):
    att = {"n": 1, "reason": reason, "success": False}
    try:
        d = lib.decide("bench-check", {"ok": False, "reason": reason}, att, [], {}, {}, "")
        answers.append(d if d is None else {k: v for k, v in dict(d).items() if not callable(v)})
    except Exception as e:  # noqa: BLE001 - reported
        answers.append({"error": repr(e)[:300]})
out["decide"] = answers
te = getattr(lib, "take_errors", None)
out["take_errors"] = dict(te()) if callable(te) else "absent"
print("JLSEED_BOX " + json.dumps(out, default=str))
'''


BOX_PYTHON = ("if [ -x ~/jh/mjvenv/bin/python ]; then PY=~/jh/mjvenv/bin/python\n"
              "elif [ -f ~/isaaclab3/env.sh ]; then source ~/isaaclab3/env.sh >/dev/null 2>&1; PY=$(command -v python)\n"
              "else echo NO_LANES_PYTHON; exit 7; fi\n")
LAB_EXAM = REPO / "pack" / "exams" / "lineage-4.json"


def lanes_python(box, prepare_exam: Path | None) -> str:
    """The box must have the lanes' python (a MuJoCo box's ~/jh/mjvenv, an Isaac box's env), the one
    stage.box.import_check_script imports in. A fresh CPU box has none until a lane prepared it: with prepare_exam
    (an exam with lab_commit and routing.scene_sha256) it is prepared here exactly as a lane does (mjlanes.prepare_mj).
    -> "present" | "prepared"."""
    from stage import box as B
    rc, o, _ = B.bash(box, "if [ -x ~/jh/mjvenv/bin/python ] || [ -f ~/isaaclab3/env.sh ]; then echo HAVE; fi", 30)
    if "HAVE" in o:
        return "present"
    if prepare_exam is None:
        raise Refused(f"{box.name} has no lanes python yet (a fresh CPU box): check it after a lane used it, or with "
                      "--prepare")
    from stage import mjlanes as M
    e = json.loads(Path(prepare_exam).read_text())
    M.prepare_mj(box, e["lab_commit"], (e.get("routing") or {})["scene_sha256"], os.environ.get("JH_SRC_REF"))
    return "prepared"


def verify_on_box(seed: Path, box_id: str, logs: Path | None, key: dict | None,
                  prepare_exam: Path | None = None) -> dict:
    """Install the seed on one of OUR x86_64 boxes exactly as a lane does (stage.box.install_library: the module's
    sha256 there, an import in the lanes' python), then on that box: the decision replay of the train logs through the
    x86_64 module, and make() + decide + take_errors()."""
    from night import jlbuild as JL
    from stage import box as B
    t0 = time.time()
    man = JL.check_manifest(seed, key)
    box = B.own_box(box_id)
    out: dict = {"box": box.id, "name": box.name, "type": box.type, "region": box.region, "ok": False}
    out["lanes_python"] = lanes_python(box, prepare_exam)
    prefix = B.install_library(box, seed)
    out["prefix"] = prefix
    rc, o, e = B.bash(box, B.import_check_script(prefix, man["module"]), 200)
    out["import"] = ([x for x in o.splitlines() if x.startswith("IMPORT_OK")] or [(o + e).strip()[-300:]])[-1]
    home = f"~/jh/jlseed/{prefix}"
    B.bash(box, f"mkdir -p {home}/logs", 30)
    if B.rsync(box, str(REPO / "night" / "jlreplay.py"), f"{home.replace('~/', '')}/replay.py", 120):
        raise RuntimeError("rsync of the replay tool failed")
    (Path(tempfile.gettempdir()) / "jlseed-box-check.py").write_text(BOX_CHECK)
    if B.rsync(box, str(Path(tempfile.gettempdir()) / "jlseed-box-check.py"), f"{home.replace('~/', '')}/check.py", 120):
        raise RuntimeError("rsync of the box check failed")
    py = BOX_PYTHON
    rc, o, e = B.bash(box, py + f"cd {home} && timeout 300 $PY check.py ~/jh/libs {prefix}", 400)
    line = [x for x in o.splitlines() if x.startswith("JLSEED_BOX ")]
    out["check"] = json.loads(line[-1][len("JLSEED_BOX "):]) if line else {"error": (o + e).strip()[-600:]}
    if logs is not None:
        if B.rsync(box, f"{logs}/", f"{home.replace('~/', '')}/logs/", 900, extra=["--delete"]):
            raise RuntimeError("rsync of the train logs failed")
        rc, o, e = B.bash(box, py + f"cd {home} && timeout 900 $PY replay.py --lib ~/jh/libs/{prefix} --logs logs "
                                    f"--out replay.json --max-points 600 >/dev/null 2>replay.err; echo RC=$?; "
                                    f"cat replay.json", 1000)
        m = re.search(r"RC=(\d+)", o)
        try:
            rep = json.loads(o[o.index("{"):]) if "{" in o else {}
        except ValueError:
            rep = {}
        out["replay"] = {"rc": int(m.group(1)) if m else None, **{k: rep.get(k) for k in
                                                                   ("ok", "summary", "points", "ms", "version", "notes",
                                                                    "n_failures")}}
    out["wall_s"] = round(time.time() - t0, 1)
    chk = out.get("check") or {}
    out["ok"] = ("IMPORT_OK" in out["import"] and chk.get("machine") == "x86_64" and "error" not in chk
                 and (logs is None or bool((out.get("replay") or {}).get("ok"))))
    return out


# ------------------------------------------------------------------------------------------------ build
def names(sha: str, library: str, out_root: Path) -> tuple[Path, Path, Path]:
    base = out_root / f"jl-seed-{sha[:8]}-{library}"
    return base, base.with_name(base.name + ".json"), base.with_name(base.name + ".harness")


def build(repo: Path, sha: str, library: str, out_root: Path = LIBS, logs: Path = TRAIN_LOGS, exam: Path | None = None,
          backbone: Path = BACKBONE, box: str | None = None, force: bool = False, fetch: bool = True,
          gate_fn=gate, verify_fn=verify_on_box) -> dict:
    """check -> assemble -> gate (--install) -> manifest; the box check when --box. Refused: raises Refused."""
    if library not in LIBRARIES:
        raise Refused(f"unknown library {library!r} (one of {', '.join(LIBRARIES)})")
    if not (Path(logs) / "calls.jsonl").is_file():
        raise Refused(f"{logs} holds no calls.jsonl (the train shift logs the replay reads)")
    src = resolve(repo, sha, fetch=fetch)
    final, man_path, hdir = names(src["sha"], library, out_root)
    if (final.exists() or man_path.exists()) and not force:
        raise Refused(f"{final} already exists (--force to rebuild it)")
    out_root.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".jlseed-{src['sha'][:8]}-", dir=out_root))
    try:
        tree = export_tree(repo, src["sha"], tmp / "tree")
        lib = tmp / "lib"
        asm = assemble(tree, library, Path(backbone), lib)
        refuse_veil(veil_problems(lib))
        key, exam_file = key_exam(exam, tmp / "key-exam.json")
        refuse_drift(lib, key)
        log(f"{library} from jane-lib {src['sha'][:8]} assembled ({len(list((lib / 'rust').rglob('*')))} files in "
            f"rust/); building and gating it")
        g = gate_fn(lib, Path(logs), exam_file, FLOOR / f"jlb-{src['sha'][:8]}-{library}", tmp / "gate.log")
        if not g.get("ok"):
            raise Refused(f"the code gate refused the {library} build of {src['sha'][:8]}: "
                          f"{g.get('failed') or 'error'}: {(g.get('text') or g.get('error') or '')[:900]}")
        from night import jlbuild as JL
        m = JL.check_manifest(lib, key)
        for p in (final, hdir):
            if p.exists():
                shutil.rmtree(p)
        lib.rename(final)
        patch = harness_patch(hdir)
        full = files_sha_full(final)
        jh = run(["git", "-C", str(REPO), "rev-parse", "HEAD"], 30).stdout.strip()
        manifest = {
            "format": FORMAT, "made_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "jane_lib": src, "library": library, "dir": str(final), "library_sha": full[:8], "library_sha256": full,
            "build_id": f"{library}-{src['sha'][:8]}-{m['sha256'][:12]}",
            "module": {k: m.get(k) for k in ("module", "artifact", "sha256", "bytes", "target", "glibc",
                                             "glibc_max_needed", "abi3", "toolchain", "clippy", "sources_sha256",
                                             "lock_sha256", "built_at")},
            "checkpoints": asm["models"], "loaders": asm["loaders"], "excluded_from_rust": asm["excluded"],
            "key": key, "gate": g, "train_logs": str(logs),
            "harness_patch": patch, "made_with": {"jane_hegemon": jh, "jlseed": sha256_file(Path(__file__))[:16]},
        }
        if not src["on_origin_main"]:
            manifest["note"] = (f"jane-lib {src['sha'][:8]} is not on origin/main"
                                + (f" (on {', '.join(src['branches'])})" if src["branches"] else " (a local commit)"))
        if box:
            log(f"checking {final.name} on box {box}")
            try:
                manifest["box"] = verify_fn(final, box, Path(logs), key)
            except Exception as e:  # noqa: BLE001 - recorded, and the seed is not ok
                manifest["box"] = {"box": box, "ok": False, "error": f"{type(e).__name__}: {e}"[:600]}
        manifest["ok"] = bool(not box or (manifest.get("box") or {}).get("ok"))
        man_path.write_text(json.dumps(manifest, indent=1) + "\n")
        log(f"{final} sha {full[:8]} (module {m['sha256'][:12]}, {m['bytes']} bytes); manifest {man_path}")
        return manifest
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check(repo: Path, sha: str, library: str = "generic-rs", backbone: Path = BACKBONE, fetch: bool = True) -> dict:
    """The Veil preparation alone (no build): {sha, ok, problems}."""
    src = resolve(repo, sha, fetch=fetch)
    with tempfile.TemporaryDirectory(prefix="jlseed-check-") as t:
        tree = export_tree(repo, src["sha"], Path(t) / "tree")
        assemble(tree, library, Path(backbone), Path(t) / "lib")
        bad = veil_problems(Path(t) / "lib")
        from night import jlbuild as JL
        drift = JL.profile_drift(Path(t) / "lib" / "rust", JL.check_key({"lang": "rust"})["clippy"])
    return {"jane_lib": src, "ok": not bad and not drift, "problems": bad, "lint_drift": drift}


# ------------------------------------------------------------------------------------------------ the override
def override(lineage: int, seed: Path, by: str, label: str | None = None, desc: str | None = None,
             driver_dir: Path | None = None) -> Path:
    """driver/seed-override-lineage-N.json for a built seed (the lineage driver uses it only when lineage N's exam
    carries night.library and the library's sha still matches: docs/operations/lineages.md)."""
    L = lineages_module()
    seed = Path(seed).resolve()
    man_path = seed.with_name(seed.name + ".json")
    if not man_path.is_file():
        raise Refused(f"{seed} has no manifest {man_path} (build it with jlseed.py build)")
    man = json.loads(man_path.read_text())
    if not man.get("ok"):
        raise Refused(f"{man_path} is not ok (box check {json.dumps(man.get('box'))[:300]})")
    full = L.files_sha_full(seed)
    if full != man["library_sha256"]:
        raise Refused(f"{seed} sha {full[:8]} differs from its manifest's {man['library_sha']} (changed since the build)")
    prob = L.rust_library_problem(seed)
    if prob:
        raise Refused(f"{seed}: {prob}")
    patch = {rel: v["path"] for rel, v in man["harness_patch"].items()}
    for rel, p in patch.items():
        if sha256_file(Path(p)) != man["harness_patch"][rel]["sha256"]:
            raise Refused(f"{p} changed since the build")
    src = man["jane_lib"]
    doc = {"library": str(seed), "library_sha": full[:16], "harness_patch": patch, "requires_exam_key": L.RUST_KEY,
           "label": label or f"Jane {man['library']} library (jane-lib {src['sha'][:8]}) + the Rust crystallizer skill",
           "desc": desc or (f"jlseed {man['build_id']}: jane-lib {src['sha'][:8]} "
                            f"({'origin/main' if src.get('on_origin_main') else 'not on origin/main'}), {man['library']}, "
                            f"module {man['module']['sha256'][:12]}, gates passed, box check "
                            f"{(man.get('box') or {}).get('type') or 'not run'}"),
           "by": by}
    d = Path(driver_dir) if driver_dir else L.DRIVER_DIR
    p = d / f"seed-override-lineage-{int(lineage)}.json"
    d.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=1) + "\n")
    tmp.replace(p)
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="scripts/jlseed.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "build"):
        s = sub.add_parser(name)
        s.add_argument("--sha", required=True)
        s.add_argument("--repo", default=str(JANE_LIB))
        s.add_argument("--library", default="generic-rs", choices=LIBRARIES)
        s.add_argument("--backbone", default=str(BACKBONE))
        s.add_argument("--no-fetch", action="store_true")
        if name == "build":
            s.add_argument("--logs", default=str(TRAIN_LOGS))
            s.add_argument("--exam")
            s.add_argument("--box")
            s.add_argument("--prepare", action="store_true", help="prepare a fresh CPU box as a lane does (needs "
                                                                     "--prepare-exam's lab_commit and scene)")
            s.add_argument("--prepare-exam", default=str(LAB_EXAM))
            s.add_argument("--out-root", default=str(LIBS))
            s.add_argument("--force", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("--seed", required=True)
    v.add_argument("--box", required=True)
    v.add_argument("--logs", default=str(TRAIN_LOGS))
    v.add_argument("--prepare", action="store_true")
    v.add_argument("--prepare-exam", default=str(LAB_EXAM))
    o = sub.add_parser("override")
    o.add_argument("--lineage", type=int, required=True)
    o.add_argument("--seed", required=True)
    o.add_argument("--by", required=True)
    o.add_argument("--label")
    o.add_argument("--desc")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "check":
            r = check(Path(a.repo), a.sha, a.library, Path(a.backbone), fetch=not a.no_fetch)
            print(json.dumps(r, indent=1))
            return 0 if r["ok"] else 3
        if a.cmd == "build":
            pe = Path(a.prepare_exam) if a.prepare else None
            m = build(Path(a.repo), a.sha, a.library, Path(a.out_root), Path(a.logs), Path(a.exam) if a.exam else None,
                      Path(a.backbone), a.box, a.force, fetch=not a.no_fetch,
                      verify_fn=lambda d, b, lg, k: verify_on_box(d, b, lg, k, pe))
            print(json.dumps({k: m.get(k) for k in ("ok", "dir", "library_sha", "build_id", "note")}, indent=1))
            return 0 if m["ok"] else 4
        if a.cmd == "verify":
            seed = Path(a.seed).resolve()
            mp = seed.with_name(seed.name + ".json")
            man = json.loads(mp.read_text()) if mp.is_file() else {}
            r = verify_on_box(seed, a.box, Path(a.logs) if a.logs else None, man.get("key"),
                              Path(a.prepare_exam) if a.prepare else None)
            if man:
                man["box"] = r
                man["ok"] = bool(r.get("ok"))
                mp.write_text(json.dumps(man, indent=1) + "\n")
            print(json.dumps(r, indent=1, default=str))
            return 0 if r.get("ok") else 4
        p = override(a.lineage, Path(a.seed), a.by, a.label, a.desc)
        print(p)
        print(p.read_text())
        return 0
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
