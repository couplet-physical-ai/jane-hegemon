#!/usr/bin/env python3
"""Run tools/restcheck.py on a GPU box over a local packages dir, in a counts-only mode, and leave nothing behind.

    timeout 7200 python3 tools/restcheck_remote.py --box <box id> --lab /data/jane-hegemon/lab/559f33f \\
        --packages <dir holding T*/ packages> --aggregate [--select all|others|exposed] [--private-out <local file>]

For a sealed packages dir (lineage-12 no-robot rest check, Hegemon runs it): the packages go to a fresh 0700 dir on the
box, the tool runs there in its counts-only mode (with --private-out: the per-body detail comes back ONLY into the
local file, 0600, never printed), the box dir is removed in every case, and this script prints the tool's aggregate
(fixed labels and counts) and nothing else: no package name, no path under --packages, no prop name, no rsync or Isaac
message (their exit codes only). --aggregate is accepted for clarity: the output is always counts only. The box needs
the lanes' Isaac 6.2 (~/isaaclab3/env.sh); the lab tree and the tool's own code (tasks/kit, tasks/__init__.py, veil,
scripts/lineages.py, pack/exams, tools/overlapcheck.py, tools/restcheck.py from this checkout) are uploaded under
~/jh/restcheck/ beside anything else on the box (kept between runs; the packages never are). Book a lane first
(set/box.sh book) and pass gpucheck (this script runs it and refuses on a non-zero exit). A copy of
tools/overlapcheck_remote.py (jh-l12-overlapfix-c) with the rest check in place of the overlap check.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import secrets
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
GPUCHECK = Path("/data/jane-hegemon/set/gpucheck.py")
HOME = "~/jh/restcheck"


def _run(argv, timeout):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout + 30, stdin=subprocess.DEVNULL,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        return p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        return 124, ""


def rsync(box, src: str, dest: str, timeout: int, extra=()) -> int:
    argv = ["timeout", str(timeout), "rsync", "-a", "--partial", "--timeout=120", *extra, "-e", box.ssh_cmd(), src,
            f"{box.target()}:{dest}"]
    return _run(argv, timeout)[0]


def ssh(box, script: str, timeout: int) -> tuple[int, str]:
    argv = box.argv("bash -s", timeout)
    try:
        p = subprocess.run(argv, input=script, capture_output=True, text=True, timeout=timeout + 30,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        return p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        return 124, ""


def code_sha() -> str:
    h = hashlib.sha256()
    for p in sorted([*(REPO / "tasks" / "kit").rglob("*.py"), REPO / "tools" / "overlapcheck.py", REPO / "tools" / "restcheck.py",
                     REPO / "scripts" / "lineages.py"]):
        h.update(p.read_bytes())
    return h.hexdigest()[:10]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--box", required=True)
    ap.add_argument("--lab", required=True, help="local lab tree (stage.box.build_lab output, e.g. /data/jane-hegemon/lab/559f33f)")
    ap.add_argument("--packages", required=True, help="local dir whose T*/ subdirs are task packages")
    ap.add_argument("--aggregate", action="store_true", help="counts only (always; accepted for clarity)")
    ap.add_argument("--select", choices=("all", "others", "exposed"), default="all")
    ap.add_argument("--private-out", default="", help="local file for the per-body detail (0600); never printed")
    ap.add_argument("--secs", type=float, default=10.0)
    ap.add_argument("--settle", type=float, default=1.0)
    ap.add_argument("--tol-mm", type=float, default=0.5)
    ap.add_argument("--conditions", choices=("all", "nominal"), default="all",
                    help="all = every condition of each package at its nominal start (default)")
    ap.add_argument("--need-gb", type=float, default=6.0)
    ap.add_argument("--timeout", type=int, default=10800)
    a = ap.parse_args(argv)
    from stage import box as B   # noqa: PLC0415
    bx = B.own_box(a.box)
    rc, _ = _run([sys.executable, str(GPUCHECK), a.box, "--need-gb", str(a.need_gb)], 120)
    if rc != 0:
        print(f"restcheck_remote: gpucheck refused (exit {rc}); nothing started")
        return 2
    lab = Path(a.lab).resolve()
    lab_dir = f"{HOME}/lab-{lab.name}"
    src_dir = f"{HOME}/src-{code_sha()}"
    priv = f"{HOME}/private/{secrets.token_hex(8)}"
    rc, _ = ssh(bx, f"mkdir -p {HOME}/private {src_dir}/tasks {src_dir}/scripts {src_dir}/pack {src_dir}/tools && "
                    f"chmod 700 {HOME}/private && mkdir -m 700 {priv}", 60)
    if rc:
        print(f"restcheck_remote: box dirs failed (exit {rc})")
        return 3
    try:
        steps = [("lab", rsync(bx, str(lab) + "/", lab_dir + "/", 2400)),
                 ("code", rsync(bx, str(REPO / "tasks" / "kit"), src_dir + "/tasks/", 600, ["--exclude", "__pycache__"])),
                 ("code", rsync(bx, str(REPO / "tasks" / "__init__.py"), src_dir + "/tasks/", 60)),
                 ("code", rsync(bx, str(REPO / "veil"), src_dir + "/", 600, ["--exclude", "__pycache__"])),
                 ("code", rsync(bx, str(REPO / "scripts" / "lineages.py"), src_dir + "/scripts/", 60)),
                 ("code", rsync(bx, str(REPO / "pack" / "exams"), src_dir + "/pack/", 60)),
                 ("code", rsync(bx, str(REPO / "tools" / "overlapcheck.py"), src_dir + "/tools/", 60)),
                 ("code", rsync(bx, str(REPO / "tools" / "restcheck.py"), src_dir + "/tools/", 60)),
                 ("packages", rsync(bx, str(Path(a.packages).resolve()) + "/", priv + "/tasks/", 2400,
                                    ["--exclude", "build/", "--exclude", "*.jpg", "--exclude", "*.png", "--exclude", "*.exr"]))]
        bad = [(k, r) for k, r in steps if r]
        if bad:
            print("restcheck_remote: upload failed: " + ", ".join(f"{k} exit {r}" for k, r in bad))
            return 3
        out = f" --private-out {priv}/detail.json" if a.private_out else ""
        script = (f"set -o pipefail; source ~/isaaclab3/env.sh >/dev/null 2>&1; cd {src_dir} && PYTHONPATH={src_dir} PYTHONDONTWRITEBYTECODE=1 "
                  f"timeout {a.timeout} python -u tools/restcheck.py --tasks-dir {priv}/tasks --select {a.select} "
                  f"--lab {lab_dir} --work {priv}/work --aggregate --secs {a.secs} --settle {a.settle} --tol-mm {a.tol_mm} --conditions {a.conditions}{out} "
                  f"2>/dev/null | grep -v '^restcheck: ran '")
        rc, stdout = ssh(bx, script, a.timeout + 120)
        print(stdout.rstrip())
        if a.private_out:
            dest = Path(a.private_out)
            old = os.umask(0o077)
            try:
                tmp = dest.with_name(dest.name + ".part")
                with open(tmp, "w") as f:
                    p = subprocess.run(bx.argv(f"cat {priv}/detail.json", 300), stdout=f, stderr=subprocess.DEVNULL,
                                       stdin=subprocess.DEVNULL, timeout=330)
                os.chmod(tmp, 0o600)
                if p.returncode == 0 and tmp.stat().st_size > 0:
                    tmp.replace(dest)
                    print("restcheck_remote: private detail copied back (0600)")
                else:
                    tmp.unlink(missing_ok=True)
                    print(f"restcheck_remote: private detail NOT copied (exit {p.returncode})")
            finally:
                os.umask(old)
        return 0 if rc == 0 else 4
    finally:
        rc, _ = ssh(bx, f"rm -rf {priv}", 300)
        print(f"restcheck_remote: box copy removed (exit {rc})")


if __name__ == "__main__":
    sys.exit(main())
