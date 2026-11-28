"""The lane's batch under the exam key `episode_wall` (L12 boundary; stage/wallcap.py): the lane's own batch module
unchanged, except that an episode cut by a wall cap is written as a TIMED-OUT result in its own dir instead of being
re-run in place.

    python -m tasks.kit.wallbatch --inner <batch module> --plan plan.json --out DIR --lanes 1 --port0 8790 --episode-timeout S

Why: learning.eval.batch run_one runs each episode as `timeout <cap> python -m <episode module> --spec <dir>/spec.json`;
when the cap cuts it there is no result.json, the batch records "no result (timeout or crash)" as infra and runs the
episode AGAIN in the same dir (and a resumed batch once more), and the final row says nothing of the cap. Here every
subprocess.run of the batch process is wrapped: an episode run that `timeout` ended (exit 124, or the run's own
TimeoutExpired, or 137 at or past the cap) or that the lane's stall watchdog killed (its STALLS line names the spec)
leaves a result.json {valid: false, timed_out: true, wall_cap_s, wall_s, invalid_reason "timed out: ..."}. The lab batch
then returns that row as final (not infra), a resumed batch counts it finished, and stage/lanes.py sees an INVALID row
with the reason (any retry of its own runs in a fresh dir). Nothing else changes: every other subprocess call, every
episode that wrote its own result, and the inner module are untouched. Stdlib only.
"""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
import time
from pathlib import Path

INNER = ("learning.eval.batch", "tasks.kit.batch", "veil.dressing.batch", "veil.lighting.batch")
EPISODE_MODULES = ("learning.eval.episode", "tasks.kit.episode")
TIMED_OUT = "timed out"      # = stage/wallcap.py TIMED_OUT


def episode_spec(argv) -> tuple[Path, int] | None:
    """(the spec path, the cap in s) of an episode run `timeout <cap> <python> -m <episode module> ... --spec <path>`,
    else None (any other command passes through untouched)."""
    if not isinstance(argv, (list, tuple)) or len(argv) < 6 or str(argv[0]) != "timeout":
        return None
    a = [str(x) for x in argv]
    if "-m" not in a or "--spec" not in a:
        return None
    i, j = a.index("-m"), a.index("--spec")
    if i + 1 >= len(a) or a[i + 1] not in EPISODE_MODULES or j + 1 >= len(a):
        return None
    try:
        cap = int(float(a[1]))
    except ValueError:
        return None
    return Path(a[j + 1]), cap


def _stalled(spec: Path) -> str | None:
    """The lane's stall watchdog line for this episode (lane.sh writes "$L/STALLS": '... killing episode pid N
    (<spec>)'), searched in the spec's parent dirs; None when it was not the watchdog."""
    for d in spec.parents:
        f = d / "STALLS"
        if f.is_file():
            try:
                lines = [ln for ln in f.read_text(errors="replace").splitlines() if f"({spec})" in ln]
            except OSError:
                return None
            return lines[-1][:300] if lines else None
    return None


def mark(spec: Path, cap: int, rc: int | None, wall_s: float) -> dict | None:
    """Write the TIMED-OUT result of an episode cut by its wall cap or by the stall watchdog; None (nothing written)
    when the episode left its own result.json or ended for any other reason."""
    d = spec.parent
    if (d / "result.json").exists():
        return None
    stall = _stalled(spec) if rc not in (None, 124) else None
    cut = rc is None or rc == 124 or (rc == 137 and wall_s >= cap - 1)
    if not cut and not stall:
        return None
    try:
        s = json.loads(spec.read_text())
    except (OSError, ValueError):
        s = {}
    why = (f"{TIMED_OUT}: the lane's stall watchdog cut it (episode log silent; {stall})" if stall else
           f"{TIMED_OUT}: the episode's wall cap {cap} s cut it after {wall_s:.0f} s (exam episode_wall; never re-run in place)")
    row = {"task": s.get("task"), "policy": s.get("policy"), "seed": s.get("seed"), "valid": False, "success": False,
           "timed_out": True, "wall_cap_s": int(cap), "wall_s": round(float(wall_s), 1), "exit": rc,
           "failure_mode": "timed_out", "invalid_reason": why[:400]}
    tmp = d / "result.json.tmp"
    tmp.write_text(json.dumps(row, indent=1))
    tmp.replace(d / "result.json")
    return row


def wrap(run):
    """subprocess.run with the TIMED-OUT marking of episode runs."""
    def wrapped(argv, *a, **k):
        ep = episode_spec(argv)
        if ep is None:
            return run(argv, *a, **k)
        t0 = time.monotonic()
        try:
            p = run(argv, *a, **k)
        except subprocess.TimeoutExpired:
            mark(ep[0], ep[1], None, time.monotonic() - t0)
            raise
        mark(ep[0], ep[1], p.returncode, time.monotonic() - t0)
        return p
    wrapped._jh_wallcap = True
    return wrapped


def install() -> None:
    """Wrap subprocess.run for this (batch) process: learning.eval.batch calls it through its module global
    `subprocess` (or tasks.kit.batch's proxy, which calls subprocess.run), so every episode run passes here."""
    if not getattr(subprocess.run, "_jh_wallcap", False):
        subprocess.run = wrap(subprocess.run)


def main(argv=None) -> int:
    a = list(argv if argv is not None else sys.argv[1:])
    if "--inner" not in a or a.index("--inner") + 1 >= len(a):
        raise SystemExit("tasks.kit.wallbatch: --inner <batch module> is required")
    i = a.index("--inner")
    inner = a[i + 1]
    del a[i:i + 2]
    if inner not in INNER:
        raise SystemExit(f"tasks.kit.wallbatch: unknown inner batch {inner!r} (want one of {list(INNER)})")
    install()
    return importlib.import_module(inner).main(a)


if __name__ == "__main__":
    sys.exit(main())
