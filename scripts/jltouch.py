#!/usr/bin/env python3
"""The touch wire grafted onto an evolved library package (D99 implementation note 4, era2-jl-touch).

jane-lib PR #12 (`WIRE_SHA`) gives jl-core the wrist requests (`TouchRequest` / `TouchReply`: wrist_force, zero_wrist,
move_until_contact, press_and_slide, spiral_search, `Routine::touch`), the wrist keys in the sensor block
(`Sensors.left_wrist` / `right_wrist`), jl-py's binding, and one routing line in bridge.py (the five ops go to
`sup.touch.call`, floor/touch.py). An Era-2 lineage's step-1 seed is not a fresh jane-lib build but the boundary's
chosen library, night-evolved, with its own rust/ tree. This tool puts the same wire on such a package:

    python3 scripts/jltouch.py check  --seed DIR                       does the wire apply (dry run, nothing written)
    python3 scripts/jltouch.py graft  --seed DIR --out DIR [--logs DIR] [--exam EXAM] [--box i-... [--prepare]
                                      [--id-logs DIR ...]] [--force]
    python3 scripts/jltouch.py verify --seed GRAFTED --box i-... [--id-logs DIR ...] [--prepare]

--prepare: a fresh CPU box gets the MuJoCo lanes' venv first (stage.mjlanes setup_script), the python the box check
imports in; an Isaac lane box already has its env.

`graft`:
1. copies the package (library/, models/, rust/; never a build dir) to a scratch dir next to --out; the seed is only
   read;
2. applies `scripts/jltouch-wire.patch` (jl-core + jl-py of the PR, paths relative to rust/) with `patch -F0` (no
   fuzz) after a dry run, and inserts the routing lines into library/bridge.py's `call()` right after its
   `op = str(req.get("op", ""))` line;
3. refuses, with the reason, when either does not apply (a hunk fails, the anchor is missing or appears twice, the
   package is not a Rust library), and when the result fails the night's Veil preparation or its lint settings drift
   from the lab's clippy profile (jlseed refuse_veil / refuse_drift);
4. rebuilds it through the night's own code gate (jlseed.gate: night.jlbuild stage = the runtime + the Veil check,
   then gate --install = x86_64 build, clippy at the key's profile, the workspace's tests, the decision replay on the
   train shift logs);
5. writes `<out>.json` (format jl-touch-1): the base package and its sha, the patch's sha and jane-lib sha, the
   bridge lines, the output's sha, the module, the gate's record;
6. with --box: `jlseed.verify_on_box` on one of OUR x86_64 boxes (install as a lane does, import, the replay through
   the x86_64 module, make() + decide), then the BEHAVIOUR IDENTITY check: the base and the grafted package installed
   side by side on that box, every logged question of each --id-logs (train shift logs) put to both (night/jlreplay's
   own loop, one copy per work order, monitor rows thinned as the gate does), twice: as logged, and with wrist keys
   added to every sensor block. Every answer must be equal; `ok` needs the box check and the identity.

A package that already carries the wire (rust/jl-core/src/touch.rs and the bridge route) is reported `present`, and
nothing is written: its seed needs no graft. Every command is bounded; nothing here starts or stops boxes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

import jlseed as S  # noqa: E402

FORMAT = "jl-touch-1"
PATCH = REPO / "scripts" / "jltouch-wire.patch"
WIRE_PR = "jane-lib PR 12 (private history)"
WIRE_SHA = os.environ.get("JH_TOUCH_WIRE_SHA", "85ba2ef299a2af94abb3bc7fa3b554509c4f4554")
TOUCH_OPS = ("wrist_force", "zero_wrist", "move_until_contact", "press_and_slide", "spiral_search")
MARK = Path("rust") / "jl-core" / "src" / "touch.rs"
CALL_DEF = "def call(sup, req: dict) -> dict:\n"
CALL_ANCHOR = '    op = str(req.get("op", ""))\n'
BRIDGE_LINES = (
    '    if op in ("wrist_force", "zero_wrist", "move_until_contact", "press_and_slide", "spiral_search"):\n'
    '        return sup.touch.call(req) if hasattr(sup, "touch") else {"kind": op, "ok": False, "reason": "no wrist '
    'reading"}\n')
COPY_SKIP = ("target", "__pycache__", ".git")
Refused = S.Refused


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} jltouch: {msg}", flush=True)


# ------------------------------------------------------------------------------------------------ the wire
def has_wire(lib: Path) -> dict:
    """{rust, bridge}: whether the package already carries each half of the wire."""
    lib = Path(lib)
    br = lib / "library" / "bridge.py"
    text = br.read_text() if br.is_file() else ""
    return {"rust": (lib / MARK).is_file(), "bridge": all(op in text for op in TOUCH_OPS) and "sup.touch.call" in text}


def bridge_grafted(text: str) -> str:
    """bridge.py with the routing lines inserted in call() after its op line. Refused: the anchor is not there once."""
    n_def = text.count(CALL_DEF)
    if n_def != 1:
        raise Refused(f"library/bridge.py has {n_def} `def call(sup, req: dict) -> dict:` lines (the routine bridge's "
                      "entry; exactly one is needed)")
    i = text.index(CALL_DEF) + len(CALL_DEF)
    if not text[i:].startswith(CALL_ANCHOR):
        raise Refused("library/bridge.py's call() does not open with `op = str(req.get(\"op\", \"\"))` (the line the "
                      "wire's routing goes after)")
    if "sup.touch.call" in text:
        raise Refused("library/bridge.py already routes to sup.touch.call but has no jl-core touch.rs (half a wire)")
    j = i + len(CALL_ANCHOR)
    return text[:j] + BRIDGE_LINES + text[j:]


def apply_patch(rust: Path, patch: Path | None = None, dry: bool = False) -> str:
    """The wire patch on a rust/ tree: no fuzz, never twice, no backup or reject files. -> patch's output. Refused with
    patch's own words when a hunk does not apply."""
    patch = patch or PATCH
    argv = ["patch", "-p1", "-F0", "-N", "--batch", "--no-backup-if-mismatch", "-r", "-", "-d", str(rust), "-i",
            str(patch)]
    r = S.run(argv + ["--dry-run"], 120)
    if r.returncode:
        bad = [x for x in (r.stdout + r.stderr).splitlines() if "FAILED" in x or "can't find" in x or "Reversed" in x
               or "malformed" in x.lower()]
        raise Refused("the wire patch does not apply to this rust/ tree: "
                      + ("; ".join(bad[:8]) or (r.stdout + r.stderr).strip()[-600:]))
    if dry:
        return r.stdout
    r = S.run(argv, 120)
    if r.returncode:
        raise Refused(f"the wire patch failed after a clean dry run: {(r.stdout + r.stderr).strip()[-600:]}")
    return r.stdout


def copy_package(seed: Path, dst: Path) -> None:
    """The package's own files (library/, models/, rust/ and anything else at its top), no build output."""
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(seed, dst, symlinks=False,
                    ignore=lambda d, names: [n for n in names if n in COPY_SKIP or n.endswith(".pyc")])
    for p in dst.rglob("*"):   # the seed may be read-only (a run's seed-library): the copy is ours to write
        if p.is_dir() or p.is_file():
            p.chmod(p.stat().st_mode | 0o200)


def seed_key(seed: Path, exam: Path | None) -> dict:
    """The night.library key: --exam's, else the seed's jlseed/jltouch manifest's, else the default."""
    from night import jlbuild as JL
    if exam is not None:
        k = (json.loads(Path(exam).read_text()).get("night") or {}).get("library")
        if k:
            return JL.check_key(k)
    mp = Path(seed).with_name(Path(seed).name + ".json")
    if mp.is_file():
        try:
            k = json.loads(mp.read_text()).get("key")
        except ValueError:
            k = None
        if isinstance(k, dict) and k.get("lang") == "rust":
            return JL.check_key(k)
    return JL.check_key({"lang": "rust"})


def check(seed: Path) -> dict:
    """Does the wire apply (dry run on a scratch copy)? -> {ok, present, problems}."""
    from night import jlbuild as JL
    seed = Path(seed).resolve()
    out = {"seed": str(seed), "ok": False, "present": False, "problems": []}
    if not JL.is_rust_library(seed):
        out["problems"].append("not a Rust library package (no rust/Cargo.toml)")
        return out
    w = has_wire(seed)
    if w["rust"] and w["bridge"]:
        out.update(ok=True, present=True)
        return out
    with tempfile.TemporaryDirectory(prefix="jltouch-check-") as t:
        lib = Path(t) / "lib"
        copy_package(seed, lib)
        try:
            apply_patch(lib / "rust", dry=True)
        except Refused as e:
            out["problems"].append(str(e))
        bp = lib / "library" / "bridge.py"
        if not bp.is_file():
            out["problems"].append("no library/bridge.py (the routine bridge the wire routes through)")
        else:
            try:
                bridge_grafted(bp.read_text())
            except Refused as e:
                out["problems"].append(str(e))
    out["ok"] = not out["problems"]
    return out


# ------------------------------------------------------------------------------------------------ graft
def graft(seed: Path, out: Path, logs: Path = S.TRAIN_LOGS, exam: Path | None = None, box: str | None = None,
          id_logs: list[Path] | None = None, force: bool = False, gate_fn=S.gate, verify_fn=None,
          prepare_exam: Path | None = None, prepare: bool = False) -> dict:
    """The graft (module doc). -> the manifest (also written to <out>.json). Refused: raises Refused."""
    from night import jlbuild as JL
    seed, out = Path(seed).resolve(), Path(out).resolve()
    if not JL.is_rust_library(seed):
        raise Refused(f"{seed} is not a Rust library package (no rust/Cargo.toml)")
    if not (seed / "library" / "bridge.py").is_file():
        raise Refused(f"{seed} has no library/bridge.py (the routine bridge the wire routes through)")
    if out == seed or seed in out.parents:
        raise Refused("--out must not be the seed or inside it (the seed is only read)")
    w = has_wire(seed)
    if w["rust"] and w["bridge"]:
        return {"format": FORMAT, "ok": True, "present": True, "dir": str(seed),
                "library_sha": S.files_sha_full(seed)[:8], "note": "the package already carries the touch wire"}
    if w["rust"] != w["bridge"]:
        raise Refused(f"{seed} carries half the touch wire (rust {w['rust']}, bridge {w['bridge']})")
    man_path = out.with_name(out.name + ".json")
    if (out.exists() or man_path.exists()) and not force:
        raise Refused(f"{out} already exists (--force to graft it again)")
    if not (Path(logs) / "calls.jsonl").is_file():
        raise Refused(f"{logs} holds no calls.jsonl (the train shift logs the gate's replay reads)")
    base_sha = S.files_sha_full(seed)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".jltouch-{base_sha[:8]}-", dir=out.parent))
    try:
        lib = tmp / "lib"
        copy_package(seed, lib)
        patched = apply_patch(lib / "rust")
        bp = lib / "library" / "bridge.py"
        bp.write_text(bridge_grafted(bp.read_text()))
        S.refuse_veil(S.veil_problems(lib))
        key = seed_key(seed, exam)
        S.refuse_drift(lib, key)
        key_file = tmp / "key-exam.json"
        key_file.write_text(json.dumps({"_doc": "jltouch: the night.library key the graft is built for",
                                        "night": {"library": key}}, indent=1) + "\n")
        log(f"{seed.name} ({base_sha[:8]}): wire applied; building and gating it")
        g = gate_fn(lib, Path(logs), key_file, S.FLOOR / f"jlt-{base_sha[:8]}", tmp / "gate.log")
        if not g.get("ok"):
            raise Refused(f"the code gate refused the grafted {seed.name}: {g.get('failed') or 'error'}: "
                          f"{(g.get('text') or g.get('error') or '')[:900]}")
        m = JL.check_manifest(lib, key)
        if out.exists():
            shutil.rmtree(out)
        lib.rename(out)
        full = S.files_sha_full(out)
        jh = S.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], 30).stdout.strip()
        base_man = seed.with_name(seed.name + ".json")
        manifest = {
            "format": FORMAT, "made_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "base": {"dir": str(seed), "library_sha": base_sha[:8], "library_sha256": base_sha,
                     "manifest": str(base_man) if base_man.is_file() else None},
            "wire": {"pr": WIRE_PR, "jane_lib": WIRE_SHA, "patch": str(PATCH.relative_to(REPO)) if PATCH.is_relative_to(REPO) else str(PATCH),
                     "patch_sha256": S.sha256_file(PATCH), "patched": [x.split("file ", 1)[-1] for x in
                                                                     patched.splitlines() if "file " in x],
                     "bridge_lines": BRIDGE_LINES},
            "dir": str(out), "library_sha": full[:8], "library_sha256": full,
            "build_id": f"touch-{base_sha[:8]}-{m['sha256'][:12]}",
            "module": {k: m.get(k) for k in ("module", "artifact", "sha256", "bytes", "target", "glibc",
                                             "glibc_max_needed", "abi3", "toolchain", "clippy", "sources_sha256",
                                             "lock_sha256", "built_at")},
            "key": key, "gate": g, "train_logs": str(logs),
            "made_with": {"jane_hegemon": jh, "jltouch": S.sha256_file(Path(__file__))[:16]},
        }
        man_path.write_text(json.dumps(manifest, indent=1) + "\n")
        if box:
            manifest.update(verify(out, box, id_logs or [Path(logs)], key, prepare_exam, verify_fn=verify_fn,
                                   prepare=prepare))
        else:
            manifest["ok"] = False
            manifest["note"] = "not box-verified (no --box): run jltouch.py verify before using it as a seed"
        man_path.write_text(json.dumps(manifest, indent=1) + "\n")
        log(f"{out} sha {full[:8]} (module {m['sha256'][:12]}); manifest {man_path}; ok {manifest['ok']}")
        return manifest
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------------------------------------ the box
DUMP = r'''import importlib, importlib.util, json, math, sys
from pathlib import Path
replay, lib, logs, out, max_points, wrist = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], int(sys.argv[5]), sys.argv[6] == "1"
spec = importlib.util.spec_from_file_location("jlreplay", replay)
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)
sys.path.insert(0, str(lib.parent))
m = importlib.import_module(f"{lib.name}.library.{R.newest_shim(lib)}")
rows = [r for r in (json.loads(x) for x in open(logs / "calls.jsonl") if x.strip()) if r.get("kind") in R.KINDS]
if len(rows) > max_points:   # thinned exactly as the gate's replay thins them
    mon = [i for i, r in enumerate(rows) if r["kind"] == "monitor"]
    keep = max(0, max_points - (len(rows) - len(mon)))
    step = max(1, math.ceil(len(mon) / max(1, keep)))
    drop = set(mon) - set(mon[::step][:keep])
    rows = [r for i, r in enumerate(rows) if i not in drop]
WRIST = {"left_wrist_force_n": [0.12, -0.3, 2.5], "left_wrist_torque_nm": [0.01, -0.02, 0.0],
         "right_wrist_force_n": [-0.05, 0.0, -1.96], "right_wrist_torque_nm": [0.0, 0.004, 0.0]}
fcache, tcache = {}, {}
copies = R.Copies(m, logs, tcache, rows)
ans, n_wrist = [], 0
for i, row in enumerate(rows):
    wo = str(row.get("work_order") or "")
    task = R.order_task(logs, wo, tcache)
    L = copies.get(wo)
    args = list(R.call_args(row, task, R.load_frames(row, logs, fcache)))
    if wrist:
        sens = [j for j, a in enumerate(args) if isinstance(a, dict) and any(
            str(k).endswith(("_gripper_opening_mm", "_arm_moving", "_gripper_effort")) for k in a)]
        for j in sens:
            args[j] = {**args[j], **WRIST}
        n_wrist += bool(sens)
    calls = [(row["kind"], getattr(L, row["kind"]), tuple(args))]
    if row["kind"] == "decide":
        calls.append(("default_decide", L.default_decide, tuple(args[:3])))
    for k, fn, ar in calls:
        try:
            a = R.comparable(fn(*ar))
        except BaseException as e:  # noqa: BLE001
            a = {"raised": f"{type(e).__name__}: {e}"[:200]}
        ans.append([i, k, a])
    copies.done(i, wo)
Path(out).write_text(json.dumps({"lib": str(lib), "n": len(ans), "rows": len(rows), "rows_with_wrist": n_wrist,
                                "answers": ans}))
print("JLTOUCH_DUMP", len(ans))
'''


def compare(a: dict, b: dict) -> dict:
    """Two answer dumps, answer by answer: {n, identical, differ, by_kind: {kind: [identical, n]}, first: [...]}."""
    xa, xb = a.get("answers") or [], b.get("answers") or []
    by: dict[str, list[int]] = {}
    first = []
    same = 0
    for p, q in zip(xa, xb):
        k = p[1]
        by.setdefault(k, [0, 0])[1] += 1
        if p == q:
            same += 1
            by[k][0] += 1
        elif len(first) < 5:
            first.append({"i": p[0], "kind": k, "base": p[2], "grafted": q[2]})
    n = max(len(xa), len(xb))
    return {"n": n, "identical": same, "differ": n - same, "by_kind": by, "first": first,
            "rows": a.get("rows"), "rows_with_wrist": [a.get("rows_with_wrist"), b.get("rows_with_wrist")],
            "ok": n > 0 and same == n and len(xa) == len(xb)}


def identity_on_box(box_id: str, base: Path, grafted: Path, id_logs: list[Path], max_points: int = 3000) -> dict:
    """Both packages installed on one of OUR x86_64 boxes; each --id-logs replayed through both (as logged, and with
    wrist keys in every sensor block); the dumps compared answer by answer."""
    from stage import box as B
    box = B.own_box(box_id)
    pb, pg = B.install_library(box, base), B.install_library(box, grafted)
    home = "jh/jltouch"
    B.bash(box, f"mkdir -p ~/{home}", 30)
    dump = Path(tempfile.gettempdir()) / "jltouch-dump.py"
    dump.write_text(DUMP)
    for src, dst in ((REPO / "night" / "jlreplay.py", "replay.py"), (dump, "dump.py")):
        if B.rsync(box, str(src), f"{home}/{dst}", 120):
            raise RuntimeError(f"rsync of {dst} failed")
    out: dict = {"base_prefix": pb, "grafted_prefix": pg, "logs": {}}
    ok = True
    for li, lg in enumerate(id_logs):
        rl = f"{home}/logs{li}"
        if B.rsync(box, f"{Path(lg)}/", f"{rl}/", 1800, extra=["--delete"]):
            raise RuntimeError(f"rsync of {lg} failed")
        rec = {}
        for wrist in (0, 1):
            dumps = {}
            for tag, prefix in (("base", pb), ("grafted", pg)):
                o = f"~/{home}/{tag}-{li}-{wrist}.json"
                rc, so, se = B.bash(box, S.BOX_PYTHON + f"cd ~/{home} && timeout 1500 $PY dump.py replay.py "
                                    f"~/jh/libs/{prefix} ~/{rl} {o} {max_points} {wrist} 2>{tag}.err | tail -1; "
                                    f"echo RC=$?", 1600)
                local = Path(tempfile.gettempdir()) / f"jltouch-{tag}-{li}-{wrist}.json"
                if "JLTOUCH_DUMP" not in so or B.rsync(box, o.replace("~/", ""), str(local), 600, down=True):
                    _, err, _ = B.bash(box, f"tail -5 ~/{home}/{tag}.err", 30)
                    raise RuntimeError(f"the answer dump of {tag} on {lg} failed: {(so + se + err).strip()[-500:]}")
                dumps[tag] = json.loads(local.read_text())
            c = compare(dumps["base"], dumps["grafted"])
            rec["with_wrist_keys" if wrist else "as_logged"] = c
            ok = ok and c["ok"]
            log(f"identity {Path(lg)} wrist={wrist}: {c['identical']}/{c['n']} identical")
        out["logs"][str(lg)] = rec
    out["ok"] = ok
    return out


def lanes_python(box_id: str) -> str:
    """The lanes' python on one of OUR boxes (an Isaac box's env, a MuJoCo box's ~/jh/mjvenv); a fresh CPU box gets
    the MuJoCo lanes' venv (stage.mjlanes setup_script: python 3.12, numpy, PIL, as the gate ran), nothing else of a
    lane. -> "present" | "venv made". (jlseed's --prepare needs an exam with routing.scene_sha256, which the exams
    lack.)"""
    from stage import box as B
    from stage import mjlanes as M
    box = B.own_box(box_id)
    probe = "if [ -x ~/jh/mjvenv/bin/python ] || [ -f ~/isaaclab3/env.sh ]; then echo HAVE; fi"
    if "HAVE" in B.bash(box, probe, 30)[1]:
        return "present"
    rc, out, err = B.bash(box, M.setup_script(), 2400)
    if rc or "HAVE" not in B.bash(box, probe, 30)[1]:
        raise RuntimeError(f"{box.name}: the lanes' venv setup failed (rc {rc}): {(err or out)[-400:]}")
    return "venv made"


def verify(grafted: Path, box: str, id_logs: list[Path], key: dict | None, prepare_exam: Path | None = None,
           verify_fn=None, identity_fn=identity_on_box, prepare: bool = False) -> dict:
    """jlseed's box check on the grafted package, then the behaviour identity against its base. -> {box, identity,
    ok}."""
    grafted = Path(grafted).resolve()
    man = json.loads(grafted.with_name(grafted.name + ".json").read_text())
    base = Path(man["base"]["dir"])
    if S.files_sha_full(base) != man["base"]["library_sha256"]:
        raise Refused(f"{base} changed since the graft (sha {S.files_sha_full(base)[:8]}, the graft's base "
                      f"{man['base']['library_sha']})")
    res: dict = {}
    if prepare:
        res["lanes_python"] = lanes_python(box)
    vf = verify_fn or (lambda d, b, lg, k: S.verify_on_box(d, b, lg, k, prepare_exam))
    try:
        res["box"] = vf(grafted, box, Path(id_logs[0]), key)
    except Exception as e:  # noqa: BLE001 - recorded, and the graft is not ok
        res["box"] = {"box": box, "ok": False, "error": f"{type(e).__name__}: {e}"[:600]}
    try:
        res["identity"] = identity_fn(box, base, grafted, [Path(x) for x in id_logs])
    except Exception as e:  # noqa: BLE001
        res["identity"] = {"ok": False, "error": f"{type(e).__name__}: {e}"[:600]}
    res["ok"] = bool((res["box"] or {}).get("ok") and (res["identity"] or {}).get("ok"))
    return res


# ------------------------------------------------------------------------------------------------ the driver's step
def out_dir(seed: Path, libs: Path = S.LIBS) -> Path:
    """Where the driver puts a seed's graft: libs/jl-touch-<the base's sha8>."""
    return Path(libs) / f"jl-touch-{S.files_sha_full(Path(seed))[:8]}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="scripts/jltouch.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--seed", required=True)
    g = sub.add_parser("graft")
    g.add_argument("--seed", required=True)
    g.add_argument("--out", required=True)
    g.add_argument("--logs", default=str(S.TRAIN_LOGS))
    g.add_argument("--exam")
    g.add_argument("--box")
    g.add_argument("--id-logs", action="append", default=None)
    g.add_argument("--prepare", action="store_true", help="a fresh CPU box: make the lanes' venv first")
    g.add_argument("--force", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("--seed", required=True)
    v.add_argument("--box", required=True)
    v.add_argument("--id-logs", action="append", default=None)
    v.add_argument("--prepare", action="store_true", help="a fresh CPU box: make the lanes' venv first")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "check":
            r = check(Path(a.seed))
            print(json.dumps(r, indent=1))
            return 0 if r["ok"] else 3
        if a.cmd == "graft":
            ids = [Path(x) for x in (a.id_logs or [a.logs])]
            m = graft(Path(a.seed), Path(a.out), Path(a.logs), Path(a.exam) if a.exam else None, a.box, ids, a.force,
                      prepare=a.prepare)
            print(json.dumps({k: m.get(k) for k in ("ok", "present", "dir", "library_sha", "build_id", "note")},
                             indent=1))
            return 0 if m.get("ok") or not a.box else 4
        seed = Path(a.seed).resolve()
        mp = seed.with_name(seed.name + ".json")
        man = json.loads(mp.read_text())
        ids = [Path(x) for x in (a.id_logs or [man.get("train_logs") or S.TRAIN_LOGS])]
        r = verify(seed, a.box, ids, man.get("key"), prepare=a.prepare)
        man.update(r)
        man.pop("note", None)
        mp.write_text(json.dumps(man, indent=1) + "\n")
        print(json.dumps({"ok": r["ok"], "box": {k: (r.get("box") or {}).get(k) for k in ("ok", "import", "replay",
                                                                                           "error")},
                          "identity": r.get("identity")}, indent=1, default=str)[:6000])
        return 0 if r["ok"] else 4
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
