#!/usr/bin/env python3
"""fit_timeouts.py: archive unit time limits that fit the data (jh-archive-gate, Nov 28 2026; docs/operations/data-archive.md).

Nov 28: lineage 11's generation-2 boundary sync (jh-archive-boundary@lineage-11.service, TimeoutStartSec=4h) was killed
by its timeout at 14:07:17Z, 4 h after it started, in the last download of its read-back; nothing alerted. A boundary
sync's time is (measured from archive/archive.log):

    wait for a running fast pass (fast.lock)      W = the longest fast pass of the last 48 h
  + full compare of the run dir                   F / R_cmp           (F = INDEX.json files of runs/<lineage>)
  + the small fast-lane prefixes                  S (about 1 min)
  + parse-check --full --fix: version listing     F / R_list          (list-object-versions of the whole prefix)
  + parse-check: read every multi-version json    M x R_m             (one capped `s3 cp` per directory group)
  + fixed                                         C

M (the json keys with more than one version) is the last count archive.log has for that lineage, scaled with the run
dir's growth since (M0 x F / F0), else F x the largest ratio M/F measured. Rates are the slowest measured (bootstrap
values below until the log has them). The unit's limit is max(4 h, 3 x predicted), rounded up to 30 min.

    fit_timeouts.py                    the table (lineage, files, multi, predicted, limit, current), read-only
    fit_timeouts.py --apply            write ~/.config/systemd/user/jh-archive-boundary@lineage-N.service.d/timeout.conf
                                       for every enabled jh-archive-boundary@lineage-N.path and the running lineage;
                                       `systemctl --user daemon-reload` only when a file changed
    fit_timeouts.py --limit N          the end-of-lineage sync's limit for lineage N, seconds (scripts/lineages.py uses
                                       it as RuntimeMaxSec of jh-archive-lineage-N-end)
    fit_timeouts.py --verify-limit N   the checksum verifier's limit for lineage N, seconds
    fit_timeouts.py --json             machine-readable

Read-only except --apply (drop-ins + daemon-reload). Never starts, stops, restarts or resets a unit.
"""
from __future__ import annotations

import argparse
import calendar
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
ADIR = Path(os.environ.get("JH_ARCHIVE_DIR", str(ROOT / "archive")))
UNIT_DIR = Path(os.environ.get("JH_SYSTEMD_USER_DIR", str(Path.home() / ".config/systemd/user")))
FLOOR_S = 4 * 3600          # the unit's old fixed limit: never below it
FACTOR = 3                  # the overseer: 3 x the predicted time
ROUND_S = 1800              # rounded up to 30 min, so the value (and a daemon-reload) changes every few hours, not each run
LOG_TAIL = 16 << 20         # the last 16 MB of archive.log (Nov 28: 2.7 MB since Nov 17)
# Bootstrap rates (measured Nov 25-28 on lineage 11; used until archive.log has its own measurements):
#   compare   3,875,007 files in 941 s (4.1k/s), 2,613,528 in 660 s, 4,239,466 in 1,106 s (3.8k/s)  -> 3,000 files/s
#   listing   list-object-versions of runs/lineage-11 (3.9M files): 10:23:44 -> 10:43 Nov 28 (~1,160 s) -> 3,000 files/s
#   reads     Nov 26 33,807 multi-version json in 8,377 s; Nov 27 41,707 in 11,871 s; Nov 28 45,121: not done after
#             13,413 s (killed in its last group)                                                   -> 0.30 s per file
#   ratio     multi / files: 320/43.6k, 34,094/1.43M (2.4 %), 41,707/2.61M, 45,121/3.88M              -> 2.4 %
BOOT = {"cmp_fps": 3000.0, "list_fps": 3000.0, "s_per_multi": 0.30, "multi_ratio": 0.024, "small_s": 120.0,
        "wait_s": 1800.0, "fixed_s": 300.0}
# The checksum verifier (archive/bin/verify_sums.py): reads every byte at <= 12 MB/s (it halves on a busy disk) plus one
# S3 listing of the prefix: bytes / 6 MB/s + files / 1,000 per s + 30 min, x 3, at least 2 h.
VERIFY = {"bps": 6e6, "fps": 1000.0, "fixed_s": 1800.0, "floor_s": 2 * 3600}

TS = r"\[(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)\]"
RE_START = re.compile(TS + r" sync start lane=boundary reason=(\S+)(?: lineage=(\S+))?")
RE_DONE = re.compile(TS + r" sync done lane=(fast|boundary) reason=\S+ failures=\d+ secs=(\d+)")
RE_FAST = re.compile(TS + r" fast (\S+) <- \S+ mode=(full|incremental) .*?(?:compared|uploaded)=(\d+) .* secs=(\d+)")
RE_PC = re.compile(TS + r" parse-check (runs/lineage-\d+): (?:parse-check \S+: )?(?:mode=(full|incremental)[^;]*?"
                   r"(?:, skipped (\d+) unchanged)?; )?(\d+) json with more than one version, read (\d+)")
RE_PLAN = re.compile(TS + r" parse-check (runs/lineage-\d+): plan json=(\d+) multi=(\d+) bytes=(\d+) skipped=(\d+) "
                     r"listing_secs=(\d+)")
RE_READS = re.compile(r" secs=(\d+) reads_secs=(\d+)\s*$")


def epoch(ts: str) -> float:
    return float(calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")))


def log_lines(path: Path) -> list[str]:
    try:
        with open(path, "rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - LOG_TAIL))
            data = f.read().decode(errors="replace")
    except OSError:
        return []
    lines = data.splitlines()
    return lines[1:] if size > LOG_TAIL else lines


def staging_plans(adir: Path) -> list[tuple[str, int, float]]:
    """(prefix, multi, mtime) of every parse-check plan left in archive/staging/parse.*/ (a check running now, or one
    that was killed: Nov 28's killed boundary sync left lineage 11's count there). Read-only; the prefix comes from the
    first key of keys.jsonl."""
    out = []
    for d in sorted(adir.glob("staging/parse.*")):
        try:
            plan = (d / "plan").read_text().split()
            with open(d / "keys.jsonl") as f:
                key = json.loads(f.readline())[0]
            mt = (d / "plan").stat().st_mtime
        except (OSError, ValueError, IndexError, TypeError):
            continue
        m = re.match(r"(runs/lineage-\d+)/", key)
        if m and len(plan) >= 2 and plan[1].isdigit():
            out.append((m.group(1), int(plan[1]), mt))
    return out


def low(xs: list[float]) -> float:
    """The 20th percentile (a slow but not freak value: Nov 25 22:44Z one compare of lineage 11 ran at 189 files/s
    while the 16 others ran at 1,760-4,300; the 3 x margin covers a freak)."""
    xs = sorted(xs)
    return xs[len(xs) // 5]


def measure(lines: list[str], now: float | None = None, plans: list | None = None) -> dict:
    """Rates and observations from archive.log lines (+ staging plans). Returns {rates, obs: {lineage: [(multi, files,
    ts)]}, points, measured}."""
    now = time.time() if now is None else now
    cmp_rates, list_rates, multi_rates, ratios, fast_secs = [], [], [], [], []
    obs: dict[str, list] = {}
    points = []
    compares: dict[str, list] = {}   # prefix -> [(epoch, files)] of full compares
    in_b = None                    # the boundary run in progress: {lineage, last_fast, files}
    plan = {}                      # prefix -> (multi, listing_secs) of the latest plan line
    for ln in lines:
        m = RE_START.match(ln)
        if m:
            in_b = {"lineage": m.group(3) or "", "last_fast": epoch(m.group(1)), "files": None}
            continue
        m = RE_FAST.match(ln)
        if m:
            t, prefix, mode, n, secs = epoch(m.group(1)), m.group(2), m.group(3), int(m.group(4)), int(m.group(5))
            if mode == "full" and prefix.startswith("runs/"):
                compares.setdefault(prefix, []).append((t, n))
                if n >= 100_000 and secs > 0:
                    cmp_rates.append(n / secs)
            if in_b is not None:
                in_b["last_fast"] = t
                if mode == "full" and prefix == f"runs/{in_b['lineage']}":
                    in_b["files"] = n
            continue
        m = RE_PLAN.match(ln)
        if m:
            prefix, multi, lsecs = m.group(2), int(m.group(4)), int(m.group(7))
            plan[prefix] = (multi, lsecs)
            files = in_b.get("files") if in_b else None
            if files and lsecs > 0 and files >= 100_000:
                list_rates.append(files / lsecs)
            continue
        m = RE_PC.match(ln)
        if m:
            t, prefix = epoch(m.group(1)), m.group(2)
            skipped, multi = int(m.group(4) or 0), int(m.group(5))
            total = multi + skipped
            files = in_b.get("files") if in_b else None
            lin = prefix.split("/", 1)[1]
            if in_b is not None and in_b["lineage"] == lin and files:
                obs.setdefault(lin, []).append((total, files, m.group(1)))
                if total >= 100:
                    ratios.append(total / files)
                pc_secs = t - in_b["last_fast"]
                rd = RE_READS.search(ln)             # since jh-archive-gate the line carries its own timing
                if rd and multi >= 1000:
                    pc_secs = int(rd.group(1))
                    multi_rates.append(int(rd.group(2)) / multi)
                elif multi >= 1000 and (m.group(3) in (None, "full")):
                    listing = files / BOOT["list_fps"]
                    multi_rates.append(max(0.0, pc_secs - listing) / multi)
                if multi >= 1000 and (rd or m.group(3) in (None, "full")):
                    points.append({"lineage": lin, "ts": m.group(1), "multi": multi, "files": files,
                                   "parse_check_s": int(pc_secs)})
            continue
        m = RE_DONE.match(ln)
        if m:
            if m.group(2) == "fast" and now - epoch(m.group(1)) <= 48 * 3600:
                fast_secs.append(int(m.group(3)))
            if m.group(2) == "boundary":
                in_b = None
    for prefix, multi, mt in plans or []:
        lin = prefix.split("/", 1)[1]
        f0 = [n for t, n in compares.get(prefix, []) if t <= mt]
        last = (obs.get(lin) or [(0, 0, "")])[-1]
        if f0 and multi and mt > (epoch(last[2]) if last[2] else 0):
            obs.setdefault(lin, []).append((multi, f0[-1], time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(mt))))
    rates = {
        "cmp_fps": low(cmp_rates[-20:]) if cmp_rates else BOOT["cmp_fps"],
        "list_fps": min(list_rates[-10:] + [BOOT["list_fps"]]),
        "s_per_multi": max(multi_rates[-10:] + [BOOT["s_per_multi"]]),
        "multi_ratio": max(ratios[-10:] + [BOOT["multi_ratio"]]),
        "small_s": BOOT["small_s"],
        "wait_s": float(max(fast_secs)) if fast_secs else BOOT["wait_s"],
        "fixed_s": BOOT["fixed_s"],
    }
    return {"rates": rates, "obs": obs, "points": points,
            "measured": {"compare": len(cmp_rates), "listing": len(list_rates), "reads": len(multi_rates),
                         "ratio": len(ratios), "fast_passes_48h": len(fast_secs)}}


def predict(files: int, multi: int, rates: dict) -> dict:
    parts = {
        "wait_fast_lock": rates["wait_s"],
        "compare": files / rates["cmp_fps"],
        "small_prefixes": rates["small_s"],
        "listing": files / rates["list_fps"],
        "reads": multi * rates["s_per_multi"],
        "fixed": rates["fixed_s"],
    }
    return {"parts": {k: int(v) for k, v in parts.items()}, "total": int(sum(parts.values()))}


def limit_s(predicted: float) -> int:
    return int(max(FLOOR_S, math.ceil(FACTOR * predicted / ROUND_S) * ROUND_S))


def estimate_multi(lineage: str, files: int, m: dict) -> tuple[int, str]:
    o = (m.get("obs") or {}).get(lineage) or []
    if o:
        m0, f0, ts = o[-1]
        return int(max(m0, m0 * files / max(f0, 1))), f"{m0} at {f0} files ({ts}), scaled"
    r = m["rates"]["multi_ratio"]
    return int(files * r), f"files x {r:.3f} (no count for this lineage yet)"


def index_prefixes(adir: Path) -> dict:
    for name in ("index-state.json", "INDEX.json"):
        try:
            return json.loads((adir / name).read_text()).get("prefixes") or {}
        except (OSError, ValueError):
            continue
    return {}


def running_lineage(root: Path) -> int | None:
    """The newest lineage (highest N with ADOPTION-RULE.md) when it has not ended; None between lineages (an old
    lineage without ended.json, e.g. lineage 1, is not the running one)."""
    best = None
    for d in (root / "runs").glob("lineage-*"):
        n = d.name.split("-", 1)[1]
        if n.isdigit() and (d / "ADOPTION-RULE.md").exists():
            best = max(best or 0, int(n))
    return best if best is not None and not (root / "runs" / f"lineage-{best}" / "ended.json").exists() else None


def enabled_lineages(unit_dir: Path) -> list[int]:
    out = set()
    for wants in unit_dir.glob("*.wants"):
        for p in wants.glob("jh-archive-boundary@lineage-*.path"):
            n = p.name[len("jh-archive-boundary@lineage-"):-len(".path")]
            if n.isdigit():
                out.add(int(n))
    return sorted(out)


def table(root: Path = ROOT, adir: Path = ADIR, unit_dir: Path = UNIT_DIR, now: float | None = None) -> dict:
    m = measure(log_lines(adir / "archive.log"), now, staging_plans(adir))
    pref = index_prefixes(adir)
    lins = set(enabled_lineages(unit_dir))
    run = running_lineage(root)
    if run is not None:
        lins.add(run)
    rows = []
    for n in sorted(lins):
        rows.append(row_for(n, m, pref, unit_dir))
    return {"rates": m["rates"], "measured": m["measured"], "points": m["points"], "running": run, "rows": rows}


def row_for(n: int, m: dict, pref: dict, unit_dir: Path = UNIT_DIR) -> dict:
    lin = f"lineage-{n}"
    e = pref.get(f"runs/{lin}") or {}
    files, nbytes = int(e.get("files") or 0), int(e.get("bytes") or 0)
    multi, why = estimate_multi(lin, files, m)
    p = predict(files, multi, m["rates"])
    cur = current_dropin(unit_dir, n)
    return {"lineage": n, "files": files, "bytes": nbytes, "multi": multi, "multi_from": why, "predicted_s": p["total"],
            "parts": p["parts"], "limit_s": limit_s(p["total"]), "current_s": cur, "verify_limit_s": verify_limit_s(files, nbytes)}


def verify_limit_s(files: int, nbytes: int) -> int:
    pred = nbytes / VERIFY["bps"] + files / VERIFY["fps"] + VERIFY["fixed_s"]
    return int(max(VERIFY["floor_s"], math.ceil(FACTOR * pred / ROUND_S) * ROUND_S))


def dropin_path(unit_dir: Path, n: int) -> Path:
    return unit_dir / f"jh-archive-boundary@lineage-{n}.service.d" / "timeout.conf"


def current_dropin(unit_dir: Path, n: int) -> int | None:
    try:
        m = re.search(r"^TimeoutStartSec=(\d+)s?$", dropin_path(unit_dir, n).read_text(), re.M)
    except OSError:
        return None
    return int(m.group(1)) if m else None


def dropin_text(r: dict, rates: dict) -> str:
    parts = ", ".join(f"{k} {v} s" for k, v in r["parts"].items())
    return (f"# Written by scripts/fit_timeouts.py --apply (jh-archive-gate): max(4 h, {FACTOR} x the predicted boundary "
            f"sync), rounded up to 30 min.\n"
            f"# lineage-{r['lineage']}: {r['files']} files, {r['multi']} multi-version json ({r['multi_from']}); "
            f"predicted {r['predicted_s']} s ({parts}).\n"
            f"# Rates: compare {rates['cmp_fps']:.0f} files/s, listing {rates['list_fps']:.0f} files/s, "
            f"{rates['s_per_multi']:.3f} s per multi-version json. Do not edit: the next run rewrites it.\n"
            f"[Service]\nTimeoutStartSec={r['limit_s']}\n")


def apply(t: dict, unit_dir: Path = UNIT_DIR, reload=None) -> list[str]:
    changed = []
    for r in t["rows"]:
        p = dropin_path(unit_dir, r["lineage"])
        if r["current_s"] == r["limit_s"]:
            continue                                   # the value is the same: the comments may differ, no rewrite
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(dropin_text(r, t["rates"]))
        tmp.replace(p)
        changed.append(f"lineage-{r['lineage']}: TimeoutStartSec {r['current_s']} -> {r['limit_s']}")
    if changed:
        (reload or daemon_reload)()
    return changed


def daemon_reload() -> None:
    env = {**os.environ, "XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")}
    subprocess.run(["timeout", "60", "systemctl", "--user", "daemon-reload"], env=env, check=False)


def limit_for(n: int, root: Path = ROOT, adir: Path = ADIR, kind: str = "sync") -> int:
    """The end-of-lineage sync's (kind 'sync') or the verifier's (kind 'verify') limit for lineage n, seconds."""
    m = measure(log_lines(adir / "archive.log"), None, staging_plans(adir))
    r = row_for(n, m, index_prefixes(adir))
    return r["verify_limit_s"] if kind == "verify" else r["limit_s"]


def write_status(d: dict, adir: Path = ADIR) -> None:
    """archive/fit.json: the last --apply run (ts, ok, error, changed, limits); `archive.sh health` alerts on ok false
    and warns when it is older than 2 h (the watch timer stopped)."""
    try:
        tmp = adir / f"fit.json.tmp.{os.getpid()}"
        tmp.write_text(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **d}, indent=1) + "\n")
        tmp.replace(adir / "fit.json")
    except OSError:
        pass


def hm(s) -> str:
    return "-" if s is None else f"{int(s) // 3600}h{int(s) % 3600 // 60:02d}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--limit", type=int, metavar="N")
    ap.add_argument("--verify-limit", type=int, metavar="N")
    a = ap.parse_args(argv)
    if a.limit is not None or a.verify_limit is not None:
        n = a.limit if a.limit is not None else a.verify_limit
        print(limit_for(n, kind="sync" if a.limit is not None else "verify"))
        return 0
    try:
        t = table()
        changed = apply(t) if a.apply else []
    except Exception as e:  # noqa: BLE001 - said in archive/fit.json, which `archive.sh health` reads
        if a.apply:
            write_status({"ok": False, "error": f"{type(e).__name__}: {e}"[:300]})
        raise
    if a.apply:
        write_status({"ok": True, "changed": changed,
                      "limits": {f"lineage-{r['lineage']}": r["limit_s"] for r in t["rows"]}})
    if a.json:
        print(json.dumps({**t, "changed": changed}, indent=1))
        return 0
    r = t["rates"]
    print(f"rates: compare {r['cmp_fps']:.0f} files/s, listing {r['list_fps']:.0f} files/s, {r['s_per_multi']:.3f} s per "
          f"multi-version json, multi/files {r['multi_ratio']:.3f}, fast-lock wait {r['wait_s']:.0f} s "
          f"(measured: {t['measured']})")
    print(f"{'lineage':>8} {'files':>9} {'multi':>7} {'predicted':>9} {'limit':>6} {'current':>7} {'verify':>6}")
    for x in t["rows"]:
        print(f"{x['lineage']:>8} {x['files']:>9} {x['multi']:>7} {hm(x['predicted_s']):>9} {hm(x['limit_s']):>6} "
              f"{hm(x['current_s']):>7} {hm(x['verify_limit_s']):>6}")
    for c in changed:
        print(f"changed: {c}")
    if a.apply and not changed:
        print("no change (no daemon-reload)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
