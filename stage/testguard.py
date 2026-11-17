"""Test-time kill guard (installed from every test package's __init__.py; scripts/tests installs it from its module).

install() wraps os.kill and os.killpg for the whole test process: a call with pid <= 1, or a killpg of pgid <= 1 or of
our own process group, raises AssertionError at once (the test that did it fails) and is recorded; a recorded
violation that some `except Exception` swallowed still turns the run red (atexit, exit status 70). Tests run under
`setsid -w` (their own session), so even a missed case could not reach the rest of the devbox.

run_box_script() runs a box-side script string (stage/lanes.py STOP, fleet/health.py STOP_LANES, ...) locally in its
own session behind the same guard as a prelude: a dangerous signal is never sent, it aborts the script (exit 3) and
is reported. The script's own pid is written to `selfpid_file` first (bash `exec`s into python, same pid), and a
bystander `sleep` is started in the script's own process group, so a test can point a pid file at the script itself
and check that its group was not signalled.
"""
from __future__ import annotations

import atexit
import os
import subprocess
import sys
import tempfile

VIOLATIONS: list[str] = []
_installed = False
_real_kill = os.kill
_real_killpg = os.killpg


def _violation(msg: str) -> None:
    VIOLATIONS.append(msg)
    raise AssertionError(f"kill guard: {msg} (signal hygiene: use stage.safekill)")


def _kill(pid, sig):
    if isinstance(pid, int) and pid <= 1:
        _violation(f"os.kill({pid}, {sig})")
    return _real_kill(pid, sig)


def _killpg(pgid, sig):
    if isinstance(pgid, int) and (pgid <= 1 or pgid == os.getpgid(0)):
        _violation(f"os.killpg({pgid}, {sig})")
    return _real_killpg(pgid, sig)


def _report() -> None:
    if VIOLATIONS:
        sys.stderr.write("kill guard: dangerous signal calls during the tests: %s\n" % VIOLATIONS)
        sys.stderr.flush()
        os._exit(70)


def install() -> None:
    global _installed
    if _installed:
        return
    os.kill, os.killpg = _kill, _killpg
    atexit.register(_report)
    _installed = True


# The same guard for a script run in a child python (prepended to the script's source).
PRELUDE = r'''
import os as _g_os, sys as _g_sys
_g_k, _g_kpg = _g_os.kill, _g_os.killpg
def _g_bad(msg):
    _g_sys.stderr.write("KILLGUARD " + msg + "\n"); _g_sys.stderr.flush(); _g_os._exit(3)
def _g_kill(pid, sig):
    if pid <= 1 or (pid == _g_os.getpid() and sig != 0):
        _g_bad("kill(%r, %r)" % (pid, sig))
    return _g_k(pid, sig)
def _g_killpg(pgid, sig):
    if pgid <= 1 or pgid == _g_os.getpgid(0):
        _g_bad("killpg(%r, %r)" % (pgid, sig))
    return _g_kpg(pgid, sig)
_g_os.kill, _g_os.killpg = _g_kill, _g_killpg
'''


def run_box_script(src: str, home: str, args: list[str] | None = None, selfpid_file: str | None = None,
                   bystander_file: str | None = None, timeout: int = 90) -> subprocess.CompletedProcess:
    """Run `python3 - args` with PRELUDE + src on stdin, HOME=home, in a new session (bash wrapper execs python)."""
    fd, path = tempfile.mkstemp(suffix=".py", dir=home)
    with os.fdopen(fd, "w") as f:
        f.write(PRELUDE + src)
    pre = ""
    if bystander_file:
        pre += f'sleep 120 </dev/null >/dev/null 2>&1 & echo $! > "{bystander_file}"; '
    if selfpid_file:
        pre += f'echo $$ > "{selfpid_file}"; '
    env = {**os.environ, "HOME": home, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    argv = ["bash", "-c", pre + 'exec "$0" "$@" < "$JH_SCRIPT"', sys.executable, "-", *(args or [])]
    env["JH_SCRIPT"] = path
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env, start_new_session=True)
    finally:
        os.unlink(path)
