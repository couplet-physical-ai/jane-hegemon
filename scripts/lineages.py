#!/usr/bin/env python3
"""The continuous lineage driver ("never stop", D35): when a lineage ends it runs the final (only if something was
promoted), records the end, freezes the next lineage and starts it; a crashed lineage is restarted. The systemd user
unit `jane-lineages.service` (scripts/systemd/) runs `lineages.py run` forever. docs/operations/lineages.md.

    scripts/lineages.py run                    the loop (one tick every 60 s)
    scripts/lineages.py tick [--dry-run] [--assume WHAT]
                                               one pass. --dry-run prints every decision and acts on nothing;
                                               --assume (dry-run only) pretends the active lineage's unit exited:
                                               `crash`, `stop-lifted` or `stopped:<core stop reason>`
    scripts/lineages.py status                 LAST.md and the active lineage's driver.json
    scripts/lineages.py end N --reason TEXT    ask the driver to end lineage N once its unit is inactive (final if it
                                               promoted, ended.json, STATUS, ledger, archive), then start N+1

States of the active lineage (the lowest runs/lineage-N with ADOPTION-RULE.md, no ended.json and no started successor):
  running      unit jane-lineage-N (or -final, or a helper jane-lineage-N-*) is active: wait
  STOP         RUN/STOP exists: do nothing (its owner restarts; the driver never deletes a STOP). Exception: a
               retired `budget: ...` STOP (the spend tracker's, gone since D101) has no owner: the driver renames it
               to STOP.retired-budget-<time> and the lineage goes on
  crashed      exited without a stop line: restart with the same arguments (backoff; 5 in 2 h -> RUN/BLOCKED, hourly)
  ended        a real stop (plateau / bar / its generations): final if promoted, ended.json, next lineage. The core's
               own `budget: ...` stop (an old --max-usd) is no end since D101: resumed without --max-usd
  not started  frozen but never started: verify the digest, start
Between lineages (the highest lineage has ended.json): exam, rule, seed, live checkout pull, freeze, start.
No budget (D101): nothing here stops, holds or sizes anything on money; a new lineage starts without --max-usd.

Files: RUN/driver.json, RUN/ended.json, RUN/BLOCKED, RUN/seed-library{,.json}, RUN/freeze.log; $JH_ROOT/driver/
{LAST.md, driver.log, BLOCKED}. An old $JH_ROOT/runs/BLOCKED-budget is ignored (D101).
"""
from __future__ import annotations

import argparse
import calendar
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

HOME = Path.home()
ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
RUNS = Path(os.environ.get("JH_RUNS", str(ROOT / "runs")))
HOLD_MAX_S = int(float(os.environ.get("JH_HOLD_MAX_H", "2")) * 3600)   # a boundary hold's default lifetime
HAND_EXAM_FROM = 11   # lineage 11 on (overseer, Nov 25): no lineage starts on a generated copy of the previous exam
FINAL_SCAN_FROM = 11   # D132 condition 3 (overseer, Nov 25): from lineage 11 on, no final without RUN/final-scan.json
HOLD_CEIL_S = 12 * 3600   # never stop: no hold, whatever its file says, outlives 12 h after the lineage ended
# jh-archive-gate (overseer, Nov 28 22:25Z): from lineage 11's end on, the boundary neither freezes nor starts lineage n
# before lineage m's archive is verified: archive/verified/lineage-m.json (archive/bin/verify_sums.py) ok, newer than
# m's ended.json and its lineage-m-end sync row (INDEX.json). An operator override is the file
# driver/ARCHIVE-WAIVED-lineage-m with a reason. Re-checked every tick (never the hourly gate).
ARCHIVE_GATE_FROM = 11
VERIFY_RETRY_S = 3600            # the driver starts the verifier at most once an hour
REFRESH_RETRY_S = 900            # ... and the stamp's quick refresh (archive/bin/verify_refresh.py) every 15 min
# the driver's own bookkeeping in an ended lineage's run dir (top level): it keeps writing them during the boundary, so
# they may change after the verification (verify_sums.py --live-allow, verify_refresh.py --allow; Hegemon 23:00Z)
ARCHIVE_ALLOW = ("driver.json", "events.jsonl", "change-ledger.jsonl", "NOTES.md", "STATUS.md")
END_RESYNC_S = 6 * 3600          # ... and re-runs a missing / failed end sync at most every 6 h
ARCHIVE_LIMIT_FALLBACK_S = 24 * 3600   # RuntimeMaxSec when scripts/fit_timeouts.py cannot predict


def read_hold(path: Path) -> tuple[str, int]:
    """(reason, lifetime s) of driver/HOLD-boundary: the reason is every line that is not `max_h: H`; `max_h` sets the
    lifetime after the lineage ended (default JH_HOLD_MAX_H = 2 h, never above 12 h)."""
    reason, max_s = [], HOLD_MAX_S
    for line in path.read_text().splitlines():
        m_ = re.match(r"\s*max_h\s*[:=]\s*([0-9.]+)\s*$", line)
        if m_:
            max_s = int(float(m_.group(1)) * 3600)
        elif line.strip():
            reason.append(line.strip())
    return (" ".join(reason)[:300] or "no reason given"), max(0, min(max_s, HOLD_CEIL_S))
DRIVER_DIR = Path(os.environ.get("JH_DRIVER_DIR", str(ROOT / "driver")))
LIVE = Path(os.environ.get("JH_LIVE_CHECKOUT", str(HOME / "src/jane-hegemon")))
SCRATCH = Path(os.environ.get("JH_DRIVER_CHECKOUT", str(ROOT / "driver-checkout")))
REMOTE = os.environ.get("JH_REMOTE_URL", "https://github.com/Exowatt-Labs/jane-hegemon.git")
CORE = Path(os.environ.get("HEGEMON_CORE", str(HOME / "src/hegemon/core/cli.ts")))
LIBS = Path(os.environ.get("JH_LIBS", str(ROOT / "libs")))
ARCHIVE_DIR = Path(os.environ.get("JH_ARCHIVE_DIR", str(ROOT / "archive")))   # scripts/archive.sh state
RETIRED_BUDGET = "budget:"       # D101: an old spend-tracker RUN/STOP or the core's own --max-usd stop: never an end
FLEET_DIR = Path(os.environ.get("FLEET_DIR", str(ROOT / "fleet")))   # the fleet controller's status.json
# D83: F_ref, the frozen reference's first-time dev score per lineage (stage/refarm.py writes it; only this driver reads it)
REF_RESULTS = Path(os.environ.get("JH_REFERENCE_RESULTS", str(ROOT / "reference" / "results")))
SPEED_FROM = 4                   # D63: the capacity plan and the warm pool act on lineage 4 and later only
WARM_EVERY_S = 1800              # D63 warm pool: at most one `fleet up` per lineage per 30 min
WARM_HOURS = 12                 # = fleet MAX_HOURS (gpubox-autooff caps at 12 h); was 4 (L14 Dec 8: fewer mid-generation shutoffs)
WARM_OD_RELEASE_EVERY_S = 600    # D64: the on-demand release (lineage end, a hold, a shrink) acts at most every 10 min
STATUS_FRESH_S = 900             # fleet status.json older than this: the warm pool does nothing
POLL_S = 60
CRASH_WINDOW_S, CRASH_LIMIT, BLOCKED_RETRY_S = 7200, 5, 3600
STOP_LIFTED_GRACE_S = 900       # a STOP's owner (e.g. boundary-restart.sh) removes it, pulls, then restarts
SETTLE_S = 120                  # never act on a lineage whose log changed in the last 2 min
SELF_UPDATE_S = 600
DEFAULTS = {"generations": 8, "candidates": 3, "bar": 0.95}
LIVE_UNTRACKED_OK = {".pi/", "xclaim.pid"}
VAULT_RECORD = re.compile(r"^vault/digests/lineage-\d+\.(json|log\.jsonl|ft\.json)$")   # .ft.json: the first-time release
HARNESS_FILES = ["skills/realtime/SKILL.md", "skills/crystallizer/SKILL.md", "settings.json", "skills/crystallizer/recipe.json"]
# D59: a lineage-4+ champion may also carry the hand skill's config (exam `vla`). It is not written into jane/ at
# adoption: the skill's model was trained under that lineage's exam, and the next exam decides on its own key.
OPTIONAL_HARNESS_FILES = {"vla/config.json", "vlm/config.json"}   # + D61: the look skill's config, the same rule
# D78: a champion's start-library.json is consumed at adoption, never carried into jane/: its round's library_in IS the
# chosen package (stage/startlib.py), so the seed library (the first shipped night's library, else library_in) already
# starts from it; the next lineage's candidates start from that seed and need no start_library choice.
CONSUMED_HARNESS_FILES = {"start-library.json"}


def adoptable_files(files: dict) -> dict:
    """A champion's harness files as jane/ on main takes them (the consumed files left out, D78)."""
    return {k: v for k, v in (files or {}).items() if k not in CONSUMED_HARNESS_FILES}
REAL_END = ("plateau:", "bar ", "ran ")   # D101: "budget:" is no end any more
MARKER = re.compile(r"(?m)^(?:\S+ lineages: (?:start|restart|resume)\b.*|\S+ boundary-restart: restarted\b.*"
                    r"|started jane-lineage-\d+ -> .*)$")
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "/bin/true"}


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def parse_iso(s: str) -> float:
    return float(calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ")))


def human(t: float) -> str:
    return time.strftime("%b %-d, %H:%MZ", time.gmtime(t))


HEALTH_FRESH_S = 7200   # archive/health.json older than this is not shown as an ALERT headline (said stale instead)


def archive_health() -> tuple[str | None, str]:
    """(an ARCHIVE ALERT headline or None, a suffix for the archive line) from archive/health.json, which every
    `archive.sh health` writes (jh-archive-watch.timer every 15 min, Hegemon's heartbeat): its first ALERT."""
    h = jload(ARCHIVE_DIR / "health.json")
    if not isinstance(h, dict):
        return None, ""
    try:
        age = time.time() - parse_iso(str(h.get("ts")))
    except (ValueError, TypeError):
        return None, "; health.json unreadable"
    if age > HEALTH_FRESH_S:
        return None, f"; archive health check stale (last {h.get('ts')})"
    al, wa = h.get("alerts") or [], h.get("warns") or []
    if al:
        more = f" (+{len(al) - 1} more)" if len(al) > 1 else ""
        return (f"ARCHIVE ALERT: {str(al[0])[:300]}{more} (archive.sh health, {h.get('ts')})",
                f"; health: {len(al)} ALERT(s), {len(wa)} warning(s) at {h.get('ts')}")
    return None, f"; health: {'OK' if not wa else f'{len(wa)} warning(s)'} at {h.get('ts')}"


def archive_status() -> tuple[str | None, str]:
    """(a STALLED or ARCHIVE ALERT headline for LAST.md line 1 or None, the archive line), from scripts/archive.sh's
    files: STALLED (first auth failure time), STALLED-1H (the stall passed 1 h), health.json (archive.sh health's first
    ALERT, jh-archive-gate), INDEX.json `updated`, archive.log `sync done`."""
    since = ""
    try:
        since = (ARCHIVE_DIR / "STALLED").read_text().strip()
    except OSError:
        pass
    if (ARCHIVE_DIR / "STALLED-1H").exists():
        if not since:
            m = re.search(r"since (\S+)", (ARCHIVE_DIR / "STALLED-1H").read_text(errors="replace"))
            since = m.group(1) if m else "?"
        head = (f"STALLED: archive sync cannot authenticate for over 1 h (since {since}); needs "
                "`aws sso login --profile exowatt-sso`")
        return head, f"- archive: auth failing since {since} (STALLED-1H)"
    if (ARCHIVE_DIR / "STALLED").exists():
        return None, f"- archive: auth failing since {since or '?'}"
    last = None
    try:
        with open(ARCHIVE_DIR / "archive.log", "rb") as f:
            f.seek(max(0, f.seek(0, 2) - 65536))
            for ln in f.read().decode(errors="replace").splitlines():
                m = re.match(r"\[(\S+)\] sync done (.*)$", ln)
                if m:
                    last = f"{m.group(1)} ({m.group(2).strip()})"
    except OSError:
        pass
    if last is None:
        upd = (jload(ARCHIVE_DIR / "INDEX.json", {}) or {}).get("updated")
        last = f"{upd} (INDEX.json)" if upd else None
    head, hs = archive_health()
    return head, (f"- archive: ok, last sync {last}{hs}" if last else f"- archive: no sync recorded yet{hs}")


def jload(p: Path, default=None):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def files_sha(d: Path) -> str:
    """stage/round.py files_sha (the library sha every event and the D28 test use)."""
    h = hashlib.sha256()
    for p in sorted(x for x in d.rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:8]


def harness_sha(files: dict) -> str:
    h = hashlib.sha256()
    for k in sorted(files):
        h.update(k.encode() + b"\0" + files[k].encode() + b"\0")
    return h.hexdigest()[:8]


# ------------------------------------------------------------------------------------------------ the seed (D35, D56)
RUST_KEY = "night.library"   # D56: lineage 4+ nights evolve a Rust library (night/jlbuild.py)
OVERRIDE_FIELDS = {"library", "library_sha", "harness_patch", "requires_exam_key", "label", "desc", "by"}
OVERRIDE_REQUIRED = {"library", "library_sha", "requires_exam_key", "label", "desc", "by"}


VERDICT_SOFT_GATES = ("first-time L2-on success",)   # pack/components.ts BASE_SOFT_GATES (D75 addendum, D80)


def gen_void(run: Path, g: int) -> str | None:
    """D113 rule 3 (lineage 10+, pack/repeatgate.ts): generation g's void cause, or None. The core's record.json `void`
    (hegemon core with Pack.voidGeneration), else the pack's own gens/gen-g/void.json (an older core records the same
    generation as champion retained; the pack's record still says void)."""
    rec = jload(run / "gens" / f"gen-{g}" / "record.json", {}) or {}
    if rec.get("void"):
        return str(rec["void"])
    v = jload(run / "gens" / f"gen-{g}" / "void.json", {}) or {}
    return str(v.get("cause") or "void (D113 rule 3)") if v.get("void") is True else None


def void_lines(runs: Path | None = None) -> list[str]:
    """D113 rule 11 (lineage 10+): one LAST.md line per void generation of a lineage that has not ended, shown until
    the next generation's verdict, so Hegemon looks at the rig before that generation finishes. The pack writes the
    event (`generation-void`) and void.json; without a void.json (every lineage before 10) nothing."""
    out = []
    for f in sorted((runs or RUNS).glob("lineage-*/gens/gen-*/void.json")):
        run, v = f.parent.parent.parent, jload(f)
        g = v.get("gen") if isinstance(v, dict) and v.get("void") is True else None
        if not isinstance(g, int) or (run / "ended.json").exists() or (run / "gens" / f"gen-{g + 1}" / "record.json").exists():
            continue
        again = " (the SECOND void in a row)" if gen_void(run, g - 1) else ""
        out.append(f"VOID: {run.name} gen {g}{again} (D113 rule 3): {str(v.get('cause') or '')[:200]}; no verdict, its "
                   f"candidates run again in gen {g + 1}; look at the rig before gen {g + 1} finishes (D113 rule 11)")
    return out


def gpu_kind_lines(runs: Path | None = None) -> list[str]:
    """D122 addendum item 2, Hegemon's wait rule (lineage 11+, exam gpu_kinds): the lanes scheduler writes
    RUN/GPU-KIND-WAITING once a GPU kind has had no box alive, preparing or launching for gpu_kinds.max_wait_min while
    scored cells of it wait (rewritten each check, removed when a box of the kind is alive again). One `GPU:` line per
    line of it, no hold: the cells keep waiting. Without the file (every lineage before 11): nothing."""
    out = []
    for f in sorted((runs or RUNS).glob("lineage-*/GPU-KIND-WAITING")):
        if (f.parent / "ended.json").exists():
            continue
        with contextlib.suppress(OSError):
            out += [f"GPU: {f.parent.name} {ln.strip()[:320]}" for ln in f.read_text(errors="replace").splitlines() if ln.strip()]
    return out


def verdict_rows(run: Path) -> list[dict]:
    """[{gen, decided, decision, class, line, candidates}] from gens/gen-*/record.json and components.json (effects)."""
    led = jload(run / "components.json", {}) or {}
    eff = {c.get("id"): c for c in led.get("candidates") or []}
    out = []
    gens = sorted((int(p.name.split("-")[1]), p) for p in (run / "gens").glob("gen-*")
                  if p.is_dir() and p.name.split("-")[1].isdigit()) if (run / "gens").is_dir() else []
    f3 = lambda x: f"{x:+.3f}" if isinstance(x, (int, float)) else "-"  # noqa: E731
    for g, p in gens:
        rec = jload(p / "record.json")
        if not rec or not rec.get("at"):
            continue
        cands = []
        for c in rec.get("candidates") or []:
            e = (eff.get(c.get("id")) or {}).get("effect") or {}
            obj = (c.get("compare") or {}).get("objective") or {}
            gates = e.get("gates") or []
            lower = e.get("lowerO", obj.get("lower"))
            sig_blocked = (not c.get("passed")) and isinstance(lower, (int, float)) and lower > 0 and bool(gates) and \
                all(x in VERDICT_SOFT_GATES for x in gates)
            cands.append({"id": c.get("id"), "label": c.get("label"), "passed": bool(c.get("passed")),
                          "class": "promoted" if rec.get("winner") == c.get("id") else
                          "significant, gate-blocked" if sig_blocked else "not promoted",
                          "dO": e.get("dO", obj.get("delta")), "ciO": e.get("ciO", obj.get("ci90")), "lowerO": lower,
                          "dK": e.get("dK"), "dF": e.get("dF"), "gates": gates})
        void = gen_void(run, g)
        if void:   # D113 rule 3: no verdict: nobody promoted, the champion not retained, the plateau count unchanged
            out.append({"gen": g, "decided": True, "decision": "void", "class": "void", "candidates": cands,
                        "line": f"gen {g}: **void** (D113 rule 3): {void[:300]}; no promotion, the champion is not "
                                "retained, the plateau count does not move; its candidates go to the next generation"})
            continue
        decision = "promoted" if rec.get("winner") else "retained"
        blocked = [x for x in cands if x["class"] == "significant, gate-blocked"]
        klass = "promoted" if rec.get("winner") else ("significant, gate-blocked" if blocked else "retained")
        if rec.get("winner"):
            w = next((x for x in cands if x["id"] == rec["winner"]), {})
            line = f"gen {g}: **promoted** {w.get('id')} \"{w.get('label')}\" (ΔO {f3(w.get('dO'))}, ΔF {f3(w.get('dF'))})"
        elif blocked:
            best = max(blocked, key=lambda x: x["lowerO"])
            ci = best.get("ciO") or [None, None]
            line = (f"gen {g}: **significant, gate-blocked** (champion retained by the rule): {len(blocked)} candidate(s) "
                    f"with ΔO lower bound > 0 stopped only by {', '.join(VERDICT_SOFT_GATES)}; best {best['id']} "
                    f"\"{best['label']}\" ΔO {f3(best['dO'])} (CI90 {f3(ci[0])}..{f3(ci[1])}), ΔK {f3(best['dK'])}, "
                    f"ΔF {f3(best['dF'])}")
        else:
            line = f"gen {g}: champion retained" + (f" (best ΔO {f3(max((x['dO'] for x in cands if isinstance(x['dO'], (int, float))), default=None))})" if cands else "")
        out.append({"gen": g, "decided": True, "decision": decision, "class": klass, "line": line, "candidates": cands})
    return out


def override_path(n: int) -> Path:
    """The operator's seed override of lineage n (docs/operations/lineages.md "Seeding a lineage on the Rust library")."""
    return DRIVER_DIR / f"seed-override-lineage-{n}.json"


def exam_has(exam: dict | None, dotted: str) -> bool:
    """The exam carries the (dotted) key with a value (null and false count as absent)."""
    cur = exam
    for k in dotted.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return False
        cur = cur[k]
    return cur is not None and cur is not False


def files_sha_full(d: Path) -> str:
    """files_sha's whole sha256 (an override may name the 8-character sha or more of it)."""
    h = hashlib.sha256()
    for p in sorted(x for x in d.rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def is_rust_library(d: Path) -> bool:
    """night/jlbuild.py is_rust_library: a library dir with a build manifest or a cargo workspace."""
    return (Path(d) / "library" / "build.json").is_file() or (Path(d) / "rust" / "Cargo.toml").is_file()


def is_rust_skill(text: str | None) -> bool:
    """night/jlbuild.py is_rust_skill: the crystallizer SKILL.md for a Rust library (front matter `library: rust`)."""
    text = text or ""
    if not text.startswith("---\n"):
        return False
    end = text.find("\n---\n", 4)
    return end > 0 and re.search(r"(?m)^library:\s*rust\s*$", text[4:end]) is not None


def rust_library_problem(d: Path) -> str | None:
    """None when d is a Rust library whose built module matches its manifest and passed every code check
    (night/jlbuild.py check_manifest, from the checkout this driver runs from); else the problem."""
    import sys   # noqa: PLC0415
    repo = str(Path(__file__).resolve().parents[1])
    if repo not in sys.path:
        sys.path.insert(0, repo)
    try:
        from night import jlbuild  # noqa: PLC0415
    except ImportError as e:   # fail closed: an override that cannot be checked is not used
        return f"night/jlbuild.py does not import here ({e})"
    try:
        jlbuild.check_manifest(Path(d))
    except (ValueError, OSError) as e:
        return str(e)
    return None


def final_scan_problem(run: Path) -> str | None:
    """D132 condition 3 (jh-draft-scan; lineage FINAL_SCAN_FROM and later): a sealed final starts only when
    RUN/final-scan.json (written by Hegemon's procedure, /data/jane-hegemon/diag/handoff-jh-draft-scan.md F) lists
    every library the final loads, each scanned by scripts/libscan.py with the own-package rule: exit 0 or 4,
    own_package.hits 0, its compiled module bound to the scanned source, and the files_sha recorded then still the
    library's now. Every library the final loads (final_libraries: the champion's and the start's) must be in the
    record by content (its files_sha is a listed one); when that set cannot be read, it is refused. RUN/final-scan-
    waived.json (the overseer's proven own-cell restriction instead) skips it. -> None when it may start, else the reason."""
    if (run / "final-scan-waived.json").is_file():
        return None
    rec = jload(run / "final-scan.json")
    if not isinstance(rec, dict) or not rec.get("libraries"):
        return "no RUN/final-scan.json (D132 condition 3: the champion library scanned line by line)"
    for lib in rec["libraries"]:
        p = Path(str(lib.get("library") or ""))
        if not p.is_dir():
            return f"final-scan.json: {p} is gone"
        if files_sha(p) != lib.get("files_sha"):
            return f"final-scan.json: {p} changed since its scan"
        if lib.get("exit") not in (0, 4) or (lib.get("own_package") or {}).get("hits") != 0:
            return f"final-scan.json: {p} has hits (exit {lib.get('exit')})"
        if (lib.get("own_package") or {}).get("compiled") not in (["compiled module bound to the source here"], None) \
                or ((p / "library" / "build.json").is_file() and not (lib.get("own_package") or {}).get("compiled")):
            return f"final-scan.json: {p}: compiled module not bound to its scanned source"
    loads = final_libraries(run)   # the record must cover what the final LOADS, matched by content (files_sha)
    if loads is None:
        return "cannot determine the final's libraries (state.json champion/seed or their rounds/<id>/round.json)"
    scanned, shas = {lib.get("files_sha") for lib in rec["libraries"]}, {}
    for role, k, p in loads:
        if not p.is_dir():
            return f"cannot determine the final's libraries (the {role} library of night {k} is gone)"
        sha = shas[p] = shas.get(p) or files_sha(p)
        if sha not in scanned:
            return f"final-scan.json: the {role} library of night {k} (files_sha {sha}) is not in the record"
    return None


def final_libraries(run: Path) -> list[tuple[str, int, Path]] | None:
    """The library dirs a lineage's final loads, read from disk: the hegemon core's finalPass (core/loop.ts) runs the
    state.json champion on dev, guard and held-out and the state.json seed ("start") on held-out; each arm is
    stage/round.py _do_eval, which runs the round's rounds/<id>/round.json library_outs (or library_out), minus the
    nights rounds/<id>/night-void.json voids (D95; every night when all are). -> [(role, night, dir)], or None when
    that cannot be read (no state.json, no candidate id, no round.json, an empty library entry)."""
    st = jload(run / "state.json")
    if not isinstance(st, dict):
        return None
    out: list[tuple[str, int, Path]] = []
    for role, key in (("champion", "champion"), ("start", "seed")):
        cid = (st.get(key) or {}).get("id") if isinstance(st.get(key), dict) else None
        if not isinstance(cid, str) or not cid or "/" in cid or cid in (".", ".."):
            return None
        rj = jload(run / "rounds" / cid / "round.json")
        outs = (rj.get("library_outs") or ([rj["library_out"]] if rj.get("library_out") else None)) \
            if isinstance(rj, dict) else None
        if not isinstance(outs, list) or not outs or not all(isinstance(x, str) and x for x in outs):
            return None
        nv = jload(run / "rounds" / cid / "night-void.json")
        nights = (nv.get("nights") if isinstance(nv, dict) else None) or {}
        if not isinstance(nights, dict):
            return None
        voided = set()
        for k in nights:
            try:
                voided.add(int(k))
            except (TypeError, ValueError):
                continue
        keep = [k for k in range(len(outs)) if k not in voided] or list(range(len(outs)))
        out += [(role, k, Path(outs[k])) for k in keep]
    return out


def run_dir(n: int) -> Path:
    return RUNS / f"lineage-{n}"


# ------------------------------------------------------------------------------------------------ the core's records
def stop_objects(text: str) -> list[tuple[int, dict]]:
    """The core's `run` exit JSON ({"stopped": ...}, printed with indent 1) with its offset in lineage.log."""
    dec, out = json.JSONDecoder(), []
    for m in re.finditer(r"(?m)^\{", text):
        try:
            obj, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(obj, dict) and "stopped" in obj:
            out.append((m.start(), obj))
    return out


def classify_log(text: str, start: int = 0) -> tuple[str, str]:
    """The latest run's outcome from lineage.log after its start: ('stop', reason) | ('crash', detail)."""
    marks = [m.end() for m in MARKER.finditer(text)]
    seg_start = max([start, *marks]) if marks else start
    seg = text[seg_start:]
    stops = stop_objects(seg)
    errs = [(m.start(), m.group(1)) for m in re.finditer(r"(?m)^hegemon: (.*)$", seg)]
    if stops and (not errs or stops[-1][0] > errs[-1][0]):
        return "stop", str(stops[-1][1]["stopped"])
    if errs:
        return "crash", f"hegemon: {errs[-1][1]}"
    return "crash", "exited without a stop line (killed, OOM or a start failure)"


def is_real_end(reason: str) -> bool:
    return reason.startswith(REAL_END)


def rule_generations(rule_text: str) -> int:
    m = re.search(r"or (\d+) generations?", rule_text)
    return int(m.group(1)) if m else DEFAULTS["generations"]


REGISTERED_APPARATUS_VOID_REASONS = frozenset({
    "d95_night_gate",
    "d113_repeat_gate",
    "p14_apparatus_void",
    "selection_apparatus_void",
})

VOID_FINAL_LABEL = "selection not tested — apparatus void; no promoted change; baseline reference only; NOT ADOPTED"
DEFAULT_COUNCIL_ATTESTATIONS_PATH = Path("/data/jane-hegemon/council/votes.jsonl")
VOID_DISPOSITION_MOTIONS = frozenset({"R2-AS2-A1-void-disposition", "R2-AS2-A1-void"})
COUNCIL_REVIEWER_ROSTER = frozenset({"fable", "astra", "neon"})
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def load_lineage_exam(n: int) -> dict:
    """Read pack/exams/lineage-N.json from LIVE if present (non-mutating)."""
    data = jload(LIVE / "pack" / "exams" / f"lineage-{n}.json", {})
    return data if isinstance(data, dict) else {}


def read_terminal_final_marker(n: int) -> tuple[dict | None, str | None]:
    """Read and validate RUN/TERMINAL-FINAL JSON for lineage n. Returns (marker_or_None, error_or_None)."""
    p = run_dir(n) / "TERMINAL-FINAL"
    if not p.exists():
        return None, None
    try:
        raw = json.loads(p.read_text())
    except (OSError, ValueError) as e:
        return None, f"unreadable {p}: {e}"
    if not isinstance(raw, dict):
        return None, f"invalid {p}: expected JSON object"
    if raw.get("lineage") != n:
        return None, f"invalid {p}: lineage={raw.get('lineage')!r} != {n}"
    if not isinstance(raw.get("terminal_final_always"), bool):
        return None, f"invalid {p}: terminal_final_always must be boolean"
    req = raw.get("required_gen", 1)
    if isinstance(req, bool) or not isinstance(req, int) or req < 1:
        return None, f"invalid {p}: required_gen={req!r} must be int >= 1"
    return raw, None


def terminal_final_always(n: int, exam: dict | None = None) -> bool:
    """R2-AS2 §1-2: True if lineage n is a pre-registered terminal lineage via frozen exam OR persisted RUN/TERMINAL-FINAL."""
    ex = exam if isinstance(exam, dict) else load_lineage_exam(n)
    if ex.get("terminal_final_always") is True:
        return True
    marker, err = read_terminal_final_marker(n)
    if err is not None:
        return True   # fail closed into readiness check rather than silently disabling mandatory final
    if isinstance(marker, dict):
        return bool(marker.get("terminal_final_always"))
    return False


def terminal_final_marker_agreement_problem(
    n: int,
    exam: dict | None = None,
    expected_digest: str | None = None,
    *,
    require_marker: bool = False,
) -> str | None:
    """R2-AS2 §1-2 (Astra #1 + Fable #2): verify RUN/TERMINAL-FINAL exists and agrees strictly with the frozen exam's
    terminal_final_always flag and exam_digest. Neither a missing marker nor a post-freeze edit on main trying to turn
    off terminal_final_always may silently disable the mandatory terminal final."""
    ex = exam if isinstance(exam, dict) else load_lineage_exam(n)
    exam_flag = ex.get("terminal_final_always") is True
    marker, err = read_terminal_final_marker(n)
    if err is not None:
        return err
    if marker is None:
        if require_marker and exam_flag:
            return (f"missing persisted {run_dir(n) / 'TERMINAL-FINAL'} while pack/exams/lineage-{n}.json sets "
                    "terminal_final_always=true (marker must be persisted at lineage start; refusing unseal)")
        return None
    marker_flag = bool(marker.get("terminal_final_always"))
    if marker_flag is not True:
        return f"invalid {run_dir(n) / 'TERMINAL-FINAL'}: terminal_final_always={marker_flag!r} != True"
    # Once RUN/TERMINAL-FINAL is persisted in RUN/, an exam missing or edited on main to turn off terminal_final_always
    # MUST NOT silently skip final: refuse disagreement!
    if isinstance(ex, dict) and ex and not exam_flag:
        return (f"disagreement between persisted {run_dir(n) / 'TERMINAL-FINAL'} (terminal_final_always=true) and "
                f"exam terminal_final_always={ex.get('terminal_final_always')!r}; refusing to skip or unseal until reconciled")
    if isinstance(ex, dict) and not ex and require_marker:
        return (f"persisted {run_dir(n) / 'TERMINAL-FINAL'} requires frozen exam agreement, but exam for lineage {n} is missing")
    m_digest = marker.get("exam_digest")
    if expected_digest and isinstance(m_digest, str) and m_digest.strip() and m_digest != expected_digest:
        return (f"disagreement between persisted {run_dir(n) / 'TERMINAL-FINAL'} exam_digest={m_digest!r} "
                f"and lineage examDigest={expected_digest!r}")
    if require_marker and expected_digest and not (isinstance(m_digest, str) and m_digest.strip()):
        return f"persisted {run_dir(n) / 'TERMINAL-FINAL'} is missing required exam_digest binding"
    return None


def project_terminal_reason(m: int, exam: dict | None = None) -> str | None:
    """R2-AS2 §3: sticky project-terminal interlock. Returns a human-readable reason if lineage m is at or beyond the
    project's final lineage (so lineage m+1 must NEVER be created, mutated, drawn, authored, or warmed)."""
    marker = jload(DRIVER_DIR / "PROJECT-TERMINAL")
    if isinstance(marker, dict):
        last = marker.get("last_lineage")
        if isinstance(last, int) and m >= last:
            why = str(marker.get("reason") or "project terminal marker").strip()
            return f"PROJECT-TERMINAL (last_lineage={last}): {why}"
    ex = exam if isinstance(exam, dict) else load_lineage_exam(m)
    if ex.get("last_lineage") is True:
        return f"pack/exams/lineage-{m}.json marks last_lineage=true"
    return None


def state_record_mismatch(run: Path, st: dict) -> str | None:
    """R2-AS2 crash guard: detect a crash between writing gens/gen-(g+1)/record.json and state.json."""
    if not st:
        return None
    g = int(st.get("gen", 0))
    nxt = run / "gens" / f"gen-{g + 1}" / "record.json"
    if nxt.exists():
        return (f"inconsistent generation state: {nxt} exists while state.json is still at gen {g} "
                "(likely crash between record.json and state.json writes); refusing to restart or unseal final")
    return None


def library_dir_sha256(d: Path) -> str:
    """Deterministic full SHA-256 over a kept library directory (matching Gate 6/7 `dir_sha256` & core `hashLibraryDirSha256`)."""
    d = Path(d)
    if not d.is_dir():
        raise ValueError(f"library artifact dir does not exist: {d}")
    files = sorted(
        (x for x in d.rglob("*") if x.is_file() and "__pycache__" not in x.parts),
        key=lambda p: p.relative_to(d).as_posix(),
    )
    if not files:
        raise ValueError(f"library artifact dir is empty: {d}")
    h = hashlib.sha256()
    for p in files:
        h.update(p.relative_to(d).as_posix().encode("utf-8") + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def night_voided_indices(rd: Path) -> set[int]:
    """D95-voided night indices from `rounds/<cand>/night-void.json` (same schema as stage/round.py)."""
    p = rd / "night-void.json"
    if not p.is_file():
        return set()
    try:
        raw = json.loads(p.read_text())
    except (OSError, ValueError) as e:
        raise ValueError(f"unreadable {p}: {e}") from e
    nights = raw.get("nights") if isinstance(raw, dict) else None
    if not isinstance(nights, dict):
        return set()
    return {int(k) for k in nights}


def resolve_kept_library_artifacts(run: Path, cand_id: str) -> list[list]:
    """Resolve canonical ordered `[[night_idx, dir_sha256], ...]` of the kept post-night deployed library
    artifact set from `RUN/rounds/<cand_id>/round.json` (`library_outs`, fallback `[library_out]`),
    excluding D95-voided nights in `night-void.json`. Fails closed if missing or empty."""
    rd = Path(run) / "rounds" / cand_id
    rj = rd / "round.json"
    if not rj.is_file():
        raise ValueError(f"missing {rj} for candidate {cand_id!r}")
    try:
        st = json.loads(rj.read_text())
    except (OSError, ValueError) as e:
        raise ValueError(f"unreadable {rj}: {e}") from e
    if not isinstance(st, dict):
        raise ValueError(f"invalid {rj}: expected JSON object")
    raw_outs = st.get("library_outs")
    if not raw_outs:
        lo = st.get("library_out")
        raw_outs = [lo] if isinstance(lo, str) and lo.strip() else []
    if not isinstance(raw_outs, list) or not raw_outs:
        raise ValueError(f"{rj}: missing or empty library_outs / library_out for candidate {cand_id!r}")
    voided = night_voided_indices(rd)
    kept: list[list] = []
    for k, raw_path in enumerate(raw_outs):
        if k in voided:
            continue
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ValueError(f"{rj}: kept night {k} has empty library path for {cand_id!r}")
        p = Path(raw_path)
        if not p.is_absolute():
            p = Path(run) / p
        kept.append([k, library_dir_sha256(p)])
    if not kept:
        raise ValueError(f"{rj}: all nights voided (D95) for candidate {cand_id!r}; no kept artifact set")
    return kept


def compute_final_student_sha256(run: Path, cand_id: str) -> str:
    """Canonical SHA-256 of the actual kept post-night deployed library artifact set
    (`[[night_idx, dir_sha256], ...]`, matching Gate 6/7 `artifact_set_sha256` & core `computeFinalStudentSha256`)."""
    kept = resolve_kept_library_artifacts(run, cand_id)
    canon = json.dumps(kept, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(canon).hexdigest()


def resolve_attestations_path(attestations_path: Path | None = None) -> Path:
    """Resolve the trusted council-configured attestations ledger path (test-only arg -> JH_COUNCIL_ATTESTATIONS env -> default).
    NEVER reads an authority path from inside RUN/VOID-FINAL-DISPOSITION.json."""
    if attestations_path is not None:
        return Path(attestations_path)
    env_p = os.environ.get("JH_COUNCIL_ATTESTATIONS", "").strip()
    if env_p:
        return Path(env_p)
    return DEFAULT_COUNCIL_ATTESTATIONS_PATH


def verify_council_attestations(
    attestations_path: Path,
    receipt_sha256: str,
    expected_reviewers: set[str],
    disp_path: Path,
) -> tuple[list[str] | None, str | None]:
    """Verify >= 2 distinct fixed-roster council reviewers (matching receipt.reviewers, subset of COUNCIL_REVIEWER_ROSTER)
    attested `vote == 'yes'` with explicit top-level `receipt_sha256` equal to the exact lowercase 64-hex SHA-256 of
    `RUN/VOID-FINAL-DISPOSITION.json` in the externally configured council attestations ledger (NO free-text search)."""
    if not attestations_path.is_file():
        return None, (f"quarantined before unseal: council attestations ledger {attestations_path} is missing "
                      f"(cannot verify independent 2-reviewer attestations for {disp_path})")
    try:
        text = attestations_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return None, f"quarantined before unseal: unreadable attestations ledger {attestations_path}: {e}"
    want_sha = receipt_sha256.lower()
    if not SHA256_HEX_RE.match(want_sha):
        return None, f"quarantined before unseal: invalid expected receipt_sha256 {receipt_sha256!r}"
    latest_by_member: dict[str, dict] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        motion = str(rec.get("motion") or "").strip()
        if motion not in VOID_DISPOSITION_MOTIONS:
            continue
        member_raw = rec.get("member")
        if not isinstance(member_raw, str):
            continue
        member = member_raw.strip().lower()
        if member not in COUNCIL_REVIEWER_ROSTER:
            continue
        explicit_sha = rec.get("receipt_sha256")
        if not isinstance(explicit_sha, str) or not SHA256_HEX_RE.match(explicit_sha) or explicit_sha != want_sha:
            continue
        latest_by_member[member] = rec
    allowed = expected_reviewers & COUNCIL_REVIEWER_ROSTER
    attested = {
        m for m, rec in latest_by_member.items()
        if isinstance(rec.get("vote"), str) and rec["vote"].strip().lower() == "yes"
        and m in allowed and m in COUNCIL_REVIEWER_ROSTER
    }
    if len(attested) < 2:
        return None, (f"quarantined before unseal: {disp_path} (sha256={want_sha}) requires >= 2 distinct fixed-roster "
                      f"council reviewers ({sorted(COUNCIL_REVIEWER_ROSTER)}) attesting vote=='yes' with explicit "
                      f"receipt_sha256 in {attestations_path} "
                      f"(matched {len(attested)}: {sorted(attested)}; expected subset of {sorted(allowed)})")
    return sorted(attested), None


def exam_required_null_count(exam: dict | None, gen: int = 1) -> int:
    """Number of required null-candidate draft slots consumed by pack/pack.ts requiredDrafts at generation `gen`."""
    if not isinstance(exam, dict):
        return 0
    nc = exam.get("null_candidate")
    if isinstance(nc, dict):
        fg = nc.get("from_gen")
        if isinstance(fg, int) and not isinstance(fg, bool) and fg >= 1 and gen >= fg:
            return 1
    return 0


def terminal_horizon(n: int, rule_text: str, exam: dict | None = None) -> tuple[int, int] | None:
    """R2-AS2 §1 + Astra/Fable Point 7: pre-registered horizon (generations, draft_slot_candidates) for a terminal lineage.
    Returns None for ordinary (non-terminal) lineages so L1-L13 behavior is unchanged.
    Fixes generations = 1 (or exam.fixed_generations / marker.required_gen).
    Draft slots (--candidates) stay at stock DEFAULTS['candidates'] (3) unless exam explicitly registers
    `fixed_draft_candidates` (NEVER reading bare `candidates` or `candidates_tested` as CLI draft slots, and NEVER
    allowing draft slots <= required null count, which would leave zero challenger!)."""
    ex = exam if isinstance(exam, dict) else load_lineage_exam(n)
    if not terminal_final_always(n, ex):
        return None
    marker, _ = read_terminal_final_marker(n)
    m_gen = (marker.get("required_gen") if isinstance(marker, dict)
             and isinstance(marker.get("required_gen"), int)
             and not isinstance(marker.get("required_gen"), bool) else None)
    ex_gen = (ex.get("fixed_generations") if isinstance(ex.get("fixed_generations"), int)
              and not isinstance(ex.get("fixed_generations"), bool) else None)
    gens = ex_gen if ex_gen is not None else (m_gen if m_gen is not None else 1)
    ex_slots = (ex.get("fixed_draft_candidates") if isinstance(ex.get("fixed_draft_candidates"), int)
                and not isinstance(ex.get("fixed_draft_candidates"), bool) else None)
    cands = ex_slots if ex_slots is not None else DEFAULTS["candidates"]
    return gens, cands


def draft_slots_problem(n: int, cands: int, exam: dict | None = None, gen: int = 1) -> str | None:
    """Fail closed if CLI --candidates (draft slots) leaves zero non-null challenger when null_candidate is active."""
    req_null = exam_required_null_count(exam, gen)
    if cands < 1:
        return f"lineage {n}: --candidates={cands} must be >= 1"
    if req_null > 0 and cands <= req_null:
        return (f"lineage {n}: --candidates={cands} leaves ZERO non-null challenger because exam.null_candidate "
                f"reserves {req_null} required draft slot(s) first (pack/pack.ts requiredDrafts; core/loop.ts "
                "remaining = count - required.length); use draft slots >= 2 (stock 3) with exam.candidates_tested=1")
    return None


def verify_void_final_disposition(
    n: int,
    run: Path,
    req_gen: int,
    record_bytes: bytes,
    rule_bytes: bytes,
    st: dict,
    *,
    attestations_path: Path | None = None,
) -> tuple[str | None, str | None]:
    """R2-AS2-A1-void: strictly validate RUN/VOID-FINAL-DISPOSITION.json before unsealing a baseline-reference final
    on a void gen-1 record. Returns (receipt_sha256, None) when valid, or (None, quarantine_reason) on ANY violation."""
    disp_path = run / "VOID-FINAL-DISPOSITION.json"
    if not disp_path.exists():
        return None, (f"quarantined before unseal: gens/gen-{req_gen}/record.json is void and {disp_path} is missing "
                      "(R2-AS2-A1-void requires an immutable 2-reviewer pre-unseal disposition receipt)")
    try:
        raw_bytes = disp_path.read_bytes()
        d = json.loads(raw_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as e:
        return None, f"quarantined before unseal: unreadable {disp_path}: {e}"
    if not isinstance(d, dict):
        return None, f"quarantined before unseal: invalid {disp_path}: expected JSON object"
    if "attestations_path" in d:
        return None, (f"quarantined before unseal: {disp_path} MUST NOT contain 'attestations_path' "
                      "(a receipt file must never choose its own authority source)")
    if d.get("lineage") != n or isinstance(d.get("lineage"), bool):
        return None, f"quarantined before unseal: {disp_path} lineage={d.get('lineage')!r} != {n}"
    if d.get("gen") != req_gen or isinstance(d.get("gen"), bool):
        return None, f"quarantined before unseal: {disp_path} gen={d.get('gen')!r} != {req_gen}"
    if d.get("disposition") != "baseline_reference_final":
        return None, f"quarantined before unseal: {disp_path} disposition={d.get('disposition')!r} != 'baseline_reference_final'"
    code = d.get("void_reason_code")
    if not isinstance(code, str) or code not in REGISTERED_APPARATUS_VOID_REASONS:
        return None, (f"quarantined before unseal: {disp_path} void_reason_code={code!r} not in frozen enum "
                      f"{sorted(REGISTERED_APPARATUS_VOID_REASONS)}")
    reviewers = d.get("reviewers")
    if not isinstance(reviewers, list):
        return None, f"quarantined before unseal: {disp_path} reviewers must be a list of >= 2 distinct fixed-roster council reviewers"
    distinct: set[str] = set()
    for r in reviewers:
        if not isinstance(r, str) or not r.strip():
            return None, f"quarantined before unseal: {disp_path} contains invalid reviewer entry {r!r}"
        rl = r.strip().lower()
        if rl not in COUNCIL_REVIEWER_ROSTER:
            return None, (f"quarantined before unseal: {disp_path} reviewer {r!r} is not in fixed council roster "
                          f"{sorted(COUNCIL_REVIEWER_ROSTER)}")
        distinct.add(rl)
    if len(distinct) < 2:
        return None, f"quarantined before unseal: {disp_path} requires >= 2 distinct fixed-roster council reviewers, got {reviewers!r}"
    want_rec = hashlib.sha256(record_bytes).hexdigest()
    got_rec = d.get("record_sha256")
    if not isinstance(got_rec, str) or got_rec.lower() != want_rec:
        return None, f"quarantined before unseal: {disp_path} record_sha256 mismatch (got {got_rec!r}, actual {want_rec})"
    want_rule = hashlib.sha256(rule_bytes).hexdigest()
    got_rule = d.get("rule_sha256")
    if not isinstance(got_rule, str) or got_rule.lower() != want_rule:
        return None, f"quarantined before unseal: {disp_path} rule_sha256 mismatch (got {got_rule!r}, actual {want_rule})"
    seed = st.get("seed") if isinstance(st.get("seed"), dict) else {}
    champ = st.get("champion") if isinstance(st.get("champion"), dict) else {}
    seed_id = seed.get("id")
    champ_id = champ.get("id")
    if not isinstance(seed_id, str) or not seed_id.strip() or not isinstance(champ_id, str) or not champ_id.strip():
        return None, "quarantined before unseal: state.seed.id / state.champion.id missing or empty"
    if d.get("seed_id") != seed_id or champ_id != seed_id:
        return None, (f"quarantined before unseal: {disp_path} seed_id={d.get('seed_id')!r} must match both "
                      f"state.seed.id={seed_id!r} and state.champion.id={champ_id!r}")
    try:
        want_student = compute_final_student_sha256(run, seed_id)
    except ValueError as e:
        return None, f"quarantined before unseal: failed to resolve kept library artifact set for seed {seed_id!r}: {e}"
    got_student = d.get("final_student_sha256")
    if not isinstance(got_student, str) or got_student.lower() != want_student:
        return None, (f"quarantined before unseal: {disp_path} final_student_sha256 mismatch "
                      f"(got {got_student!r}, actual {want_student})")
    receipt_sha = hashlib.sha256(raw_bytes).hexdigest()
    _, att_err = verify_council_attestations(
        resolve_attestations_path(attestations_path), receipt_sha, distinct, disp_path
    )
    if att_err:
        return None, att_err
    return receipt_sha, None


def terminal_final_readiness(
    n: int,
    run: Path,
    st: dict,
    rule_text: str,
    exam: dict | None = None,
) -> tuple[str | None, str | None]:
    """R2-AS2 §1-2 + R2-AS2-A1-void: validate pre-unseal readiness for a terminal lineage.
    Returns (problem_or_None, verified_void_disposition_sha256_or_None)."""
    if not terminal_final_always(n, exam):
        return None, None
    expected_digest = (st.get("examDigest") if isinstance(st, dict) else None) or rule_digest(rule_text)
    marker_err = terminal_final_marker_agreement_problem(n, exam, expected_digest, require_marker=True)
    if marker_err:
        return marker_err, None
    horizon = terminal_horizon(n, rule_text, exam)
    if horizon is None:
        return None, None
    req_gen, _ = horizon
    if not st:
        return f"terminal final requires committed gen {req_gen}, but state.json is missing", None
    seed_id = (st.get("seed") or {}).get("id") if isinstance(st.get("seed"), dict) else None
    champ_id = (st.get("champion") or {}).get("id") if isinstance(st.get("champion"), dict) else None
    if not isinstance(seed_id, str) or not seed_id.strip():
        return "terminal final refused: state.seed.id is missing or empty", None
    if not isinstance(champ_id, str) or not champ_id.strip():
        return "terminal final refused: state.champion.id is missing or empty", None
    g = int(st.get("gen", 0))
    if g != req_gen:
        return (f"terminal final requires committed gen {req_gen}, but state.json is at gen {g} "
                "(refusing premature unseal, e.g. END-REQUEST or end-rule at gen 0)"), None
    rec_path = run / "gens" / f"gen-{req_gen}" / "record.json"
    if not rec_path.exists():
        return f"terminal final requires committed {rec_path}, which is missing", None
    try:
        rec_bytes = rec_path.read_bytes()
        rec = json.loads(rec_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as e:
        return f"terminal final requires committed {rec_path}, which is unreadable: {e}", None
    if not isinstance(rec, dict):
        return f"terminal final schema error: {rec_path} must be a JSON object", None
    if rec.get("gen") != req_gen or isinstance(rec.get("gen"), bool):
        return f"terminal final record mismatch: {rec_path} has gen={rec.get('gen')!r}, expected {req_gen}", None
    if "winner" not in rec:
        return (f"terminal final schema error: {rec_path} is missing explicit key 'winner' "
                "(must be null or non-empty string)"), None
    winner = rec["winner"]
    if winner is not None and (not isinstance(winner, str) or not winner.strip()):
        return f"terminal final schema error: {rec_path} has invalid winner={winner!r} (must be null or non-empty string)", None
    promos = st.get("promotions")
    if not isinstance(promos, list):
        return "terminal final schema error: state.promotions must be a list", None
    if rec.get("void"):
        if winner is not None:
            return (f"quarantined before unseal: {rec_path} is void ({rec.get('void')}) "
                    f"but has non-null winner={winner!r}"), None
        if len(promos) != 0 or champ_id != seed_id:
            return (f"quarantined before unseal: {rec_path} is void ({rec.get('void')}), but state.json has "
                    f"champion={champ_id!r} (seed={seed_id!r}) and {len(promos)} promotion(s)"), None
        rule_path = run / "ADOPTION-RULE.md"
        if not rule_path.exists():
            return f"quarantined before unseal: {rule_path} is missing", None
        disp_sha, disp_err = verify_void_final_disposition(n, run, req_gen, rec_bytes, rule_path.read_bytes(), st)
        if disp_err:
            return disp_err, None
        return None, disp_sha
    if winner:
        if champ_id != winner or not any(p.get("gen") == req_gen and p.get("id") == winner for p in promos):
            return (f"terminal final state mismatch: {rec_path} promoted {winner!r}, but state.json has "
                    f"champion={champ_id!r}, promotions={promos!r}"), None
    else:
        if champ_id != seed_id or len(promos) != 0:
            return (f"terminal final state mismatch: {rec_path} has winner=None, but state.json has "
                    f"champion={champ_id!r} (seed={seed_id!r}), promotions={promos!r}"), None
    return None, None


def terminal_final_readiness_problem(
    n: int,
    run: Path,
    st: dict,
    rule_text: str,
    exam: dict | None = None,
) -> str | None:
    """Backward-compatible wrapper returning only the readiness error string (or None when ready)."""
    err, _ = terminal_final_readiness(n, run, st, rule_text, exam)
    return err


def orphan_record_matches(orphan_rec: dict, rebuilt_rec: dict) -> tuple[bool, list[str]]:
    """R2-AS2 Fable #4: verify a rebuilt gens/gen-K/record.json matches an archived orphan record in winner, void,
    and every comparison (dev/guard scores & CIs). Any difference -> quarantine before unseal."""
    diffs: list[str] = []
    if orphan_rec.get("gen") != rebuilt_rec.get("gen"):
        diffs.append(f"gen: orphan={orphan_rec.get('gen')!r} != rebuilt={rebuilt_rec.get('gen')!r}")
    if orphan_rec.get("winner") != rebuilt_rec.get("winner"):
        diffs.append(f"winner: orphan={orphan_rec.get('winner')!r} != rebuilt={rebuilt_rec.get('winner')!r}")
    if (orphan_rec.get("void") or None) != (rebuilt_rec.get("void") or None):
        diffs.append(f"void: orphan={orphan_rec.get('void')!r} != rebuilt={rebuilt_rec.get('void')!r}")
    if orphan_rec.get("guard") != rebuilt_rec.get("guard"):
        diffs.append(f"guard: orphan={orphan_rec.get('guard')!r} != rebuilt={rebuilt_rec.get('guard')!r}")
    oc = orphan_rec.get("candidates") or []
    rc = rebuilt_rec.get("candidates") or []
    if len(oc) != len(rc):
        diffs.append(f"candidates count: orphan={len(oc)} != rebuilt={len(rc)}")
    else:
        for i, (a, b) in enumerate(zip(oc, rc)):
            for k in ("id", "passed", "screenedOut", "gate", "compare"):
                if a.get(k) != b.get(k):
                    diffs.append(f"candidates[{i}].{k}: orphan={a.get(k)!r} != rebuilt={b.get(k)!r}")
    return len(diffs) == 0, diffs


def no_promotion_replicate_report(final: dict) -> dict | None:
    """R2-AS2 Fable #5: registered report form when final ran with zero promoted change (two sealed reads of the
    same library): both raw arm values, replicate spread (champ - seed), lower of the two as headline level, and
    NONE of the heldout_* criteria lines quoted as a pass or fail."""
    arms = final.get("arms") if isinstance(final, dict) else None
    if not isinstance(arms, dict):
        return None
    ch = arms.get("champ-heldout")
    sh = arms.get("seed-heldout")
    if not isinstance(ch, dict) or not isinstance(sh, dict):
        return None
    cv = ch.get("objective", ch.get("score"))
    sv = sh.get("objective", sh.get("score"))
    if not isinstance(cv, (int, float)) or not isinstance(sv, (int, float)):
        return None
    spread = round(float(cv) - float(sv), 6)
    headline = min(float(cv), float(sv))
    return {
        "champ_heldout": float(cv),
        "seed_heldout": float(sv),
        "replicate_spread": spread,
        "headline_level": headline,
        "heldout_criteria_quoted": False,
    }


def rule_digest(rule_text: str) -> str | None:
    m = re.search(r"Exam digest `([0-9a-f]{16})`", rule_text)
    return m.group(1) if m else None


def parse_execstart(value: str) -> dict:
    """systemctl show -p ExecStart of a jane-lineage-N unit -> the lineage.sh start arguments."""
    m = re.search(r"argv\[\]=(.*?) ;", value)
    argv = (m.group(1) if m else value).split()
    out = {}
    for k, cast in (("generations", int), ("candidates", int), ("max-usd", float), ("bar", float)):
        if f"--{k}" in argv:
            i = argv.index(f"--{k}")
            if i + 1 < len(argv):
                try:
                    out[k.replace("-", "_")] = cast(argv[i + 1])
                except ValueError:
                    pass
    return out


def core_spend(run: Path) -> float:
    """core spend.ts spendTotal: the sum of usd over RUN/spend.jsonl."""
    total = 0.0
    try:
        for line in (run / "spend.jsonl").read_text().splitlines():
            if line.strip():
                try:
                    total += float(json.loads(line).get("usd") or 0)
                except ValueError:
                    pass
    except OSError:
        pass
    return round(total, 2)


def ledger_max_usd(run: Path) -> float | None:
    """The latest operator budget change in RUN/change-ledger.jsonl (`change-applied`, subject `max-usd`,
    summary "... --max-usd 3000 -> 5000 ...")."""
    out = None
    try:
        lines = (run / "change-ledger.jsonl").read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("kind") == "change-applied" and row.get("subject") == "max-usd":
            m = re.search(r"--max-usd \d+(?:\.\d+)? -> (\d+(?:\.\d+)?)", row.get("summary", ""))
            if m:
                out = float(m.group(1))
    return out


def lineage_numbers() -> list[int]:
    out = []
    for p in RUNS.glob("lineage-*"):
        m = re.fullmatch(r"lineage-(\d+)", p.name)
        if m and p.is_dir():
            out.append(int(m.group(1)))
    return sorted(out)


def started(n: int) -> bool:
    r = run_dir(n)
    return (r / "state.json").exists() or (r / "lineage.log").exists()


def active_lineage() -> tuple[str, int | None]:
    """('active', N) for the lineage the driver watches, ('boundary', M) when the highest lineage has ended, or
    ('none', None). A lineage without ended.json whose successor has started is superseded (lineage 1)."""
    ns = [n for n in lineage_numbers() if (run_dir(n) / "ADOPTION-RULE.md").exists()]
    open_ = [n for n in ns if not (run_dir(n) / "ended.json").exists() and not any(started(k) for k in ns if k > n)]
    if open_:
        return "active", min(open_)
    ended = [n for n in ns if (run_dir(n) / "ended.json").exists()]
    return ("boundary", max(ended)) if ended else ("none", None)


# ------------------------------------------------------------------------------------------------ exam + rule texts
def exam_diff(a: dict, b: dict, prefix: str = "") -> list[str]:
    """What changed between two exam files (`_doc` and `heldout_tokens_file` excluded: notes and the Vault's draw)."""
    j = lambda v: json.dumps(v, separators=(", ", ": "))  # noqa: E731
    out = []
    for k in sorted(set(a) | set(b)):
        if not prefix and k in ("_doc", "heldout_tokens_file"):
            continue
        key = f"{prefix}{k}"
        if k not in a:
            out.append(f"`{key}` added: `{j(b[k])}`")
        elif k not in b:
            out.append(f"`{key}` removed (was `{j(a[k])}`)")
        elif a[k] != b[k]:
            if isinstance(a[k], dict) and isinstance(b[k], dict):
                out += exam_diff(a[k], b[k], key + ".")
            elif isinstance(a[k], list) and isinstance(b[k], list):
                parts = [f"+`{j(x)}`" for x in b[k] if x not in a[k]] + [f"−`{j(x)}`" for x in a[k] if x not in b[k]]
                out.append(f"`{key}`: {', '.join(parts) or 'reordered'}")
            else:
                out.append(f"`{key}`: `{j(a[k])}` → `{j(b[k])}`")
    return out


# Block offsets no lineage may own (D41): +16..+19 of every cell's block are the smoke / test offsets. Must match
# stage/seedcheck.py RESERVED_OFFSETS (checked by scripts/tests/test_lineages.py).
RESERVED_OFFSETS = ((16, 19),)
# D81: the known task's per-cell pages of every split, in the order lineages use them (page start; PAGE_SIZE seeds each,
# 42 cells x stride 20 = 840 used). The first is stage/exam.py SPLITS; the rest are its SPLIT_PAGES, added by
# lineages/lineage-5/boundary.patch at the 4 -> 5 boundary (checked by scripts/tests/test_boundary_patch.py). Lineage 5
# (hand-written) owns dev +0..+5 of 963000 and guard +12..+15 of 961000; a generated lineage 6 takes dev +6..+11 of
# 963000 and guard +0..+3 of 965000; lineage 7 dev +0..+5 of 964000; dev runs out again at lineage 9, guard at 10.
# D99 implementation note 2: dev 966000 and 967000, guard 968000, added by lineages/lineage-9/boundary.patch at the
# 8 -> 9 boundary (pre-registered; until then the frozen compiler refuses them, so a lineage 9 exam written before the
# boundary freezes only after the patch). Lineage 9 takes dev +0..+5 of 966000 and guard +12..+15 of 965000; lineage
# 10 dev +6..+11 of 966000 and guard +0..+3 of 968000; dev runs out again at lineage 13, guard at 14.
# L12 -> L13 gap (diag/l12-l13-gap-procedure.md step 3e; written in the gap, not pre-registered): dev 969000, added by
# lineages/lineage-13/boundary.patch at the 12 -> 13 boundary. Lineage 13 takes dev +0..+5 of 969000 and guard
# +12..+15 of 968000; guard runs out at lineage 14, dev at 15.
SEED_PAGES = {"dev": (960000, 963000, 964000, 966000, 967000, 969000), "guard": (961000, 965000, 968000)}
PAGE_SIZE = 1000
BOUNDARY_PATCH = "lineages/lineage-{n}/boundary.patch"   # D81: a pre-registered `git diff` of frozen files


def next_window(start: int, width: int, stride: int) -> tuple[int, int] | None:
    """The first window of `width` offsets at or after `start` that misses every reserved range and fits the stride."""
    lo = start
    while True:
        hi = lo + width - 1
        if hi >= stride:
            return None
        clash = [r for r in RESERVED_OFFSETS if lo <= r[1] and r[0] <= hi]
        if not clash:
            return lo, hi
        lo = max(r[1] for r in clash) + 1


def next_owned_seeds(exam_m: dict) -> dict | None:
    """Lineage m's seeds moved to the next unused offsets inside every cell's block (D40: lineage 3 owns dev +4..+9 and
    guard +4..+7; lineage 4 then takes dev +10..+15 and guard +8..+11), so a generated exam measures fresh layouts and
    passes the freeze's seed check. None when the exam has no owned offsets (lineages 1-2: the copy keeps its seeds and
    the seed check, if enabled, decides). When the next offsets no longer fit in the stride, the next page of the split
    (SEED_PAGES, D81) from offset +0. Raises Blocked when no page is left: the frozen compiler's split pages
    (stage/exam.py SPLIT_PAGES) must be widened by a pre-registered boundary patch (lineages/lineage-N/boundary.patch)."""
    sch = exam_m.get("seed_scheme") or {}
    owned = sch.get("owned")
    if sch.get("kind") != "per-cell" or not owned:
        return None
    stride = int(sch.get("stride", 20))
    seeds, new_owned = dict(exam_m["seeds"]), {}
    for split, key in (("dev", "dev_base"), ("guard", "guard_base")):
        if split not in owned:
            continue
        lo, hi = int(owned[split][0]), int(owned[split][1])
        width = hi - lo + 1
        win = next_window(hi + 1, width, stride)
        block = int(seeds[key]) - (int(seeds[key]) % stride)
        if win is None:   # D81: the split's next page, from +0
            later = [p for p in SEED_PAGES.get(split, ()) if p > block]
            win = next_window(0, width, stride) if later else None
            if win is None:
                raise Blocked(f"no fresh {split} seed offsets left: the next lineage needs {width} offsets after +{hi}, "
                              f"outside the reserved smoke/test offsets (D41), within the per-cell stride {stride}, "
                              f"and no {split} page after {block} (SEED_PAGES); widen the frozen compiler's pages "
                              f"(stage/exam.py SPLIT_PAGES) with a pre-registered lineages/lineage-N/boundary.patch "
                              f"and hand-write the next exam")
            block = later[0]
            cells = len(exam_m.get("conditions") or ()) * len(exam_m.get("profiles") or ())
            if stride * cells > PAGE_SIZE:
                raise Blocked(f"{cells} cells x stride {stride} do not fit a {PAGE_SIZE}-seed {split} page")
        nlo, nhi = win
        seeds[key] = block + nlo
        new_owned[split] = [nlo, nhi]
    return {"seeds": seeds, "seed_scheme": {**sch, "owned": {**owned, **new_owned}}}


PATCH_REFUSED = ("pack/exams/", "lineages/", "runs/", "vault/digests/")   # D81: never a boundary patch's business


def patch_files(text: str) -> list[str]:
    """The repo files a `git diff` touches (its `diff --git a/X b/X` headers), sorted."""
    return sorted({m_.group(2) for m_ in re.finditer(r"(?m)^diff --git a/(\S+) b/(\S+)$", text)})


def patch_summary(text: str) -> str:
    """A boundary patch's first non-empty line before its first `diff --git` (git apply ignores that header)."""
    for line in text.split("\ndiff --git ", 1)[0].splitlines() if not text.startswith("diff --git ") else []:
        if line.strip():
            return line.strip()[:160]
    return ""


def generated_exam(m: int, n: int, exam_m: dict, when: float) -> dict:
    e = dict(exam_m)
    e.pop("era2_step", None)   # D99: a ramp step is a hand-written exam (scripts/era2.py plan); a copy runs normally
    moved = next_owned_seeds(exam_m)
    if moved:
        e.update(moved)
    what = ("seeds moved to the next unused offsets (" + ", ".join(
        f"{k} +{v[0]}..+{v[1]}" for k, v in moved["seed_scheme"]["owned"].items()) + ")") if moved else "same seeds"
    e["_doc"] = (f"Lineage-{n} exam: lineage {m}'s exam (same task, conditions, profiles, reps and instrument; {what}), "
                 f"generated by scripts/lineages.py at the lineage-{m} boundary ({iso(when)}) because no "
                 f"hand-written pack/exams/lineage-{n}.json existed. The Vault draws a fresh held-out set "
                 f"(heldout_tokens_file is filled by scripts/freeze.sh). Lineage {m}'s notes: {exam_m.get('_doc', '')}")
    e["heldout_tokens_file"] = ""
    return e


# ------------------------------------------------------------------------------------------------ first-time (D44)
FT_TID = re.compile(r"^T\d{3,4}$")   # tasks/tid.py TID_RE
FT_MIN_TASKS = 4
# D73 (seed-text fix, overseer Nov 19): the crystallizer skill's "the digital twin is clean ... the light is always right"
# is our text priming the comparison the live frames then fail (veil-unprompted, docs/findings/2026-11-19-veil-unprompted.md);
# from lineage 4 on the seed harness carries the reworded sentence, whichever seed (Python carry-over or Rust override).
SEED_TEXT_FIX_FROM = 4
SEED_TEXT_FIXES = [
    ("skills/crystallizer/SKILL.md",
     re.compile(r"The digital twin is clean:\s+the lenses are never smudged,\s+nothing lags,\s+the light is always right\.\s+The\s+floor is messier\."),
     "The digital twin is a tidy copy of the bench kept for rehearsals: it leaves out the wear, the clutter and the\n"
     "small hiccups of a working day. The floor is messier."),
]


def seed_text_fixes(n: int, files: dict[str, str]) -> dict[str, str]:
    """D73: the harness files lineage n's seed changes (rel -> new text); {} below SEED_TEXT_FIX_FROM or when the old
    sentence is absent (a night or a candidate already rewrote it: their words stand)."""
    out = {}
    if n < SEED_TEXT_FIX_FROM:
        return out
    for rel, pat, repl in SEED_TEXT_FIXES:
        t = files.get(rel)
        if t and pat.search(t):
            out[rel] = pat.sub(repl, t, count=1)
    return out


FT_POOL_FROM_LINEAGE = 4   # D52: the ready pool feeds every boundary from 3 -> 4 on (lineage 3 was hand-integrated)
FT_FALLBACK_FROM_LINEAGE = 4   # D72: the 3-task fallback, only into lineage 4+ and only when lineage n's exam opts in
FT_DRAWN_KEYS = ("dev", "reps", "heldout_reps", "plan", "split_draw", "heldout_tokens_file")


def components_key(runs: Path | None = None) -> str:
    """D62: what the component ledger depends on (pack/components.ts): every lineage's candidates, generation verdicts
    and round markers, by path, size and mtime. A new candidate, verdict or screen changes it."""
    runs = runs or RUNS
    h = hashlib.sha256()
    for lin in sorted(runs.glob("lineage-*")):
        files = [*lin.glob("gens/gen-*/cands/*/candidate.json"), *lin.glob("gens/gen-*/record.json"),
                 *lin.glob("rounds/*/no-change.json"), *lin.glob("rounds/*/instrument-void.json"),
                 *lin.glob("rounds/*/*-invalid.json")]
        for p in sorted(files):
            try:
                st = p.stat()
            except OSError:
                continue
            h.update(f"{p.relative_to(runs)}\t{st.st_size}\t{st.st_mtime_ns}\n".encode())
    return h.hexdigest()[:16]


def ft_drawn(exam: dict) -> bool:
    ft = exam.get("first_time") or {}
    return bool(ft.get("tasks") and ft.get("dev") and int(ft.get("reps") or 0) > 0)


def _task_spec(tj: dict) -> dict:
    """A task's exam spec from its task.json (or another spec); D99: its `family` when it has one (an Era-1 task has
    none, so its spec is exactly as before)."""
    return {"conditions": list(tj["conditions"]), "profiles": list(tj["profiles"]), "backend": dict(tj.get("backend") or {}),
            **({"family": tj["family"]} if "family" in tj else {})}


def exam_task_ids(exam: dict) -> set[str]:
    """Every task id an exam names: first_time (tasks, dev), graduated, first_time_carry (D44, D52)."""
    ft = exam.get("first_time") or {}
    return (set(ft.get("tasks") or {}) | set(ft.get("dev") or []) | set((exam.get("graduated") or {}).get("tasks") or {})
            | set((exam.get("first_time_carry") or {}).get("tasks") or {}))


def exam_kept_out(exam: dict | None, n: int) -> dict[str, str]:
    """D124: the task ids an exam keeps out of lineage n's first-time batch, TID -> why: every `era2.withdrawn` task, and
    every `era2.reserve` entry out at or before lineage n (`out_at` <= n; an entry without a readable `out_at` counts as
    out: a reserve task never comes back by itself, D99). Only an exam's own hand-listing can bring one back."""
    x = (exam or {}).get("era2") or {}
    out = {t: f"era2.withdrawn ({str(w)[:80]})" for t, w in sorted((x.get("withdrawn") or {}).items())}
    for t, r in sorted((x.get("reserve") or {}).items()):
        at = r.get("out_at") if isinstance(r, dict) else None
        try:
            past = at is None or int(at) <= n
        except (TypeError, ValueError):
            past = True
        if past and t not in out:
            out[t] = f"era2.reserve (out_at {at})"
    for t, h in sorted((x.get("held") or {}).items()):   # lineage 11 on: held for lineage n only (scripts/era2.py --hold)
        if isinstance(h, dict) and h.get("lineage") == n and t not in out:
            out[t] = f"era2.held (lineage {n}: {str(h.get('why') or '')[:80]})"
    return out


def drop_kept_out(exam: dict, n: int) -> tuple[dict, dict[str, str]]:
    """D124: lineage n's merged exam without the first-time tasks (first_time.tasks / dev, first_time_carry.tasks) that
    exam_kept_out names; the graduated set is never touched (exam n's own graduated tasks are Hegemon's choice, D99).
    -> (exam, {TID: why} dropped)."""
    kept = exam_kept_out(exam, n)
    ft = exam.get("first_time") or {}
    car = exam.get("first_time_carry") or {}
    held = {t for t, w in kept.items() if w.startswith("era2.held")}   # wait in first_time_carry, never the reserve
    gone = {t: kept[t] for t in sorted(set(ft.get("tasks") or {}) | set(car.get("tasks") or {}))
            if t in kept and not (t in held and t not in (ft.get("tasks") or {}))}
    if not gone:
        return exam, {}
    park = {t: (ft.get("tasks") or {})[t] for t in sorted(gone) if t in held}
    e = json.loads(json.dumps(exam))
    if e.get("first_time"):
        e["first_time"]["tasks"] = {t: s for t, s in (e["first_time"].get("tasks") or {}).items() if t not in gone}
        if isinstance(e["first_time"].get("dev"), list):
            e["first_time"]["dev"] = [t for t in e["first_time"]["dev"] if t not in gone]
    if e.get("first_time_carry"):
        e["first_time_carry"]["tasks"] = {t: s for t, s in (e["first_time_carry"].get("tasks") or {}).items()
                                         if t not in gone or t in park}
    if park:   # era2.held: out of lineage n's batch, waiting unseen in first_time_carry for n + 1 (no reserve entry)
        c = e.get("first_time_carry") or {"since_lineage": n, "why": f"era2.held for lineage {n} only: these wait, "
                                                                     f"unseen, for a later lineage"}
        e["first_time_carry"] = {**c, "tasks": dict(sorted({**(c.get("tasks") or {}), **park}.items()))}
    x = e.get("era2") or {}
    reserve = dict(x.get("reserve") or {})
    for t in gone:   # a withdrawn task not yet in the reserve joins it, as scripts/era2.py apply_cuts does
        if t in park:
            continue
        if t not in reserve:
            sp = (ft.get("tasks") or {}).get(t) or (car.get("tasks") or {}).get(t) or {}
            reserve[t] = {"family": int((sp.get("family") if isinstance(sp, dict) else 0) or 0), "out_at": n,
                          "why": gone[t], "left": "first_time" if t in (ft.get("tasks") or {}) else "first_time_carry"}
    if x or reserve:
        e["era2"] = {**x, "reserve": dict(sorted(reserve.items()))}
    return e, gone


# D83 (overseer, Nov 20): a task authored for lineage >= 6 enters the ready pool's join only with a passing record of the
# frozen reference (task.json validation.reference, written by `python3 -m tasks.reference check`). The same rule as
# tasks/reference.py `admits` (tested equal), inline so the boundary never depends on that import.
D83_FROM_LINEAGE = 6
# D88 (overseer, Nov 21 03:10Z; pre-registered before lineage 7's boundary and before its pool reached the cap): from
# lineage 7 on, a boundary joins at most D88_CAP first-time tasks (the ready pool + hand-listed + sealed carry), so the
# cost-capped plan keeps R >= 2. Over the cap, a room-balanced subset of the ready pool joins: at most D88_PER_ROOM per
# room, rooms taken round-robin, the order of rooms and of tasks within a room a random permutation by D88_SEED (fixed
# now, never changed). The rest stay `ready` and join a later boundary (lineage 8's pool).
D88_FROM_LINEAGE = 7
D88_CAP = 20
D88_PER_ROOM = 4
D88_SEED = "D88-de7464b868c297d1"


# D90 (Hegemon, Nov 22; pre-registered before the 7 -> 8 boundary): from lineage 8 on, train cells unreachable by
# construction are repaired at the boundary (scripts/trainrepair.py; logged by Driver.d90_repair). Its replacement seeds
# come from each graduated task's top train page, which the graduation allocator therefore never hands out.
D90_FROM_LINEAGE = 8


def d90_reserved(n: int, split: str) -> int:
    """Pages at the top of a split's range graduation_plan keeps free for lineage n: D90's train page from lineage 8."""
    return 1 if split == "train" and n >= D90_FROM_LINEAGE else 0


def _trmod():
    """scripts/trainrepair.py next to this driver (D90)."""
    import importlib.util   # noqa: PLC0415
    import sys   # noqa: PLC0415
    mod = sys.modules.get("jh_trainrepair")
    if mod is None:
        spec = importlib.util.spec_from_file_location("jh_trainrepair", Path(__file__).resolve().with_name("trainrepair.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules["jh_trainrepair"] = mod
        spec.loader.exec_module(mod)
    return mod


def _e2mod():
    """scripts/era2.py next to this driver (D99 Era 2: the step rule, the known cap's rotation, the family-balanced
    join, the per-family reporting)."""
    import importlib.util   # noqa: PLC0415
    import sys   # noqa: PLC0415
    mod = sys.modules.get("jh_era2")
    if mod is None:
        spec = importlib.util.spec_from_file_location("jh_era2", Path(__file__).resolve().with_name("era2.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules["jh_era2"] = mod
        spec.loader.exec_module(mod)
    return mod


TOUCH_GRAFT_TIMEOUT_S = 3600   # D99 note 4: the touch graft's code gate (build, clippy, tests, replay) at most


def touch_needed(exam: dict | None) -> bool:
    """D99 note 4: an exam with `era` >= 2 needs a seed library that carries the touch wire (jane-lib #12: the wrist
    requests in jl-core, jl-py's binding, bridge.py's route to sup.touch.call). Lineages 1-8's exams have no `era`."""
    try:
        return int((exam or {}).get("era") or 0) >= 2
    except (TypeError, ValueError):
        return False


def _jtmod():
    """scripts/jltouch.py next to this driver (D99 note 4: the touch wire grafted onto an evolved library package)."""
    import importlib.util   # noqa: PLC0415
    import sys   # noqa: PLC0415
    mod = sys.modules.get("jh_jltouch")
    if mod is None:
        spec = importlib.util.spec_from_file_location("jh_jltouch", Path(__file__).resolve().with_name("jltouch.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules["jh_jltouch"] = mod
        spec.loader.exec_module(mod)
    return mod


def touch_status_path(n: int) -> Path:
    """driver/touch-graft-lineage-n.json: the touch graft of lineage n's seed (read by LAST.md)."""
    return DRIVER_DIR / f"touch-graft-lineage-{n}.json"


def d88_room(tj: dict) -> str:
    """D88's room key: task.json `room` if set, else its `setting` up to the first comma or colon, lowercased."""
    r = str(tj.get("room") or "").strip()
    if not r:
        r = re.split(r"[,:]", str(tj.get("setting") or ""), maxsplit=1)[0]
    return re.sub(r"\s+", " ", r).strip().lower() or "?"


def d88_select(rooms: dict[str, str], room_used: dict[str, int], room_left: int) -> tuple[list[str], list[str]]:
    """D88: pick at most room_left of the ready pool's tasks ({tid: room}), room-balanced (at most D88_PER_ROOM per room
    counting room_used, the tasks a room already has in the batch), rooms round-robin, ties by D88_SEED. -> (joined,
    deferred), both sorted."""
    import random   # noqa: PLC0415
    rng = random.Random(D88_SEED)
    by: dict[str, list[str]] = {}
    for tid in sorted(rooms):
        by.setdefault(rooms[tid], []).append(tid)
    order = sorted(by)
    rng.shuffle(order)
    for r in order:
        rng.shuffle(by[r])
    joined: list[str] = []
    used = dict(room_used)
    progressed = True
    while len(joined) < room_left and progressed:
        progressed = False
        for r in order:
            if len(joined) >= room_left:
                break
            if by[r] and used.get(r, 0) < D88_PER_ROOM:
                joined.append(by[r].pop(0))
                used[r] = used.get(r, 0) + 1
                progressed = True
    deferred = sorted(t for r in by for t in by[r])
    return sorted(joined), deferred
D83_LIBRARY_SHA, D83_HARNESS_SHA, D83_BAR, D83_MIN_CELLS = "2c7c6cb521d2bab9", "1d0d6f6dfab480eb", 0.60, 16


def task_authored_for(tj: dict, ledger: dict | None) -> int | None:
    """task.json `authored_for`, else the diversity ledger's `lineage`, else the id's hundreds digit (T6xx -> 6)."""
    v = tj.get("authored_for")
    if isinstance(v, int) and not isinstance(v, bool):
        return v
    tid = str(tj.get("id") or "")
    for e in (ledger or {}).get("tasks") or []:
        if isinstance(e, dict) and e.get("task") == tid:
            try:
                return int(e.get("lineage"))
            except (TypeError, ValueError):
                break
    return (int(tid[1]) if len(tid) == 4 else int(tid[1:3])) if FT_TID.match(tid) else None   # tasks/tid.py lineage_of


def _refmod():
    """tasks/reference.py of the checkout this driver runs from (stdlib only): the reference bars live there."""
    import sys   # noqa: PLC0415
    repo = str(Path(__file__).resolve().parents[1])
    if repo not in sys.path:
        sys.path.insert(0, repo)
    from tasks import reference  # noqa: PLC0415
    return reference


def d83_admits(tj: dict, ledger: dict | None) -> tuple[bool, str]:
    """(admitted, why not): a task authored for lineage >= 6 needs a passing, real (not --fake) D83 reference record,
    at its bar (tasks/reference.py bar_for: 0.60; a direct-known Era-2 task, origin "era2-direct": 0.90)."""
    n = task_authored_for(tj, ledger)
    if n is None or n < D83_FROM_LINEAGE:
        return True, ""
    rec = (tj.get("validation") or {}).get("reference")
    if not isinstance(rec, dict):
        return False, "no validation.reference record (python3 -m tasks.reference check <TID>)"
    if rec.get("fake"):
        return False, "the record is a --fake stand-in"
    if rec.get("library_sha") != D83_LIBRARY_SHA or rec.get("harness_sha") != D83_HARNESS_SHA:
        return False, f"the record is not the D83 reference's ({rec.get('library_sha')}/{rec.get('harness_sha')})"
    try:
        cells, mean, bar = int(rec.get("cells")), float(rec.get("mean")), float(rec.get("bar"))
    except (TypeError, ValueError):
        return False, "the record has no cells/mean/bar"
    want = _refmod().bar_for(tj, ledger)   # D99 note 5 ruling 1: D83_BAR, or 0.90 for a direct-known Era-2 task
    if bar != want:
        return False, f"bar {bar} != {want}" + (" (a direct-known task: python3 -m tasks.reference rejudge <TID>)"
                                                if want != D83_BAR and bar == D83_BAR else "")
    if cells < D83_MIN_CELLS:
        return False, f"{cells} valid cells < {D83_MIN_CELLS}"
    if mean > want:
        return False, f"reference mean {mean:.3f} > {want} (too easy for the frozen reference)"
    if rec.get("pass") is not True:
        return False, "the record says pass false"
    return True, ""


def graduation_plan(m: int, exam_m: dict, run_m: Path) -> dict | None:
    """Lineage m's first-time tasks at the m -> m+1 boundary (D44); None unless m's exam had a drawn first_time block.

    - first-time-dev tasks graduate: known in m+1 (train / dev / guard), their own fresh (task, seed) offsets: dev the
      next window after +0..+R-1 of the exam's dev reps, guard and train from +0 (never used), skipping D41's +16..+19;
    - first-time-held-out tasks scored at m's final (the Vault's first-time release, RUN/heldout/tasks/<TID>) graduate
      too (dev from +0: only +16..+19 validation seeds were ever used in the dev range);
    - held-out tasks never scored (no final) stay first-time: `carry` (the Vault hands their sealed packages to m+1's
      draw, vault ft-carry);
    - tasks graduated earlier move to their next windows; a task whose offsets are used up (+0..+15) moves to its next
      page of blocks in the same split range (D81, `pages`: stage/firsttime.py seed_of). Raises Blocked when no page
      is left."""
    if not ft_drawn(exam_m):
        return None
    ft = exam_m["first_time"]
    FT = _ftmod()
    stride = int((exam_m.get("seed_scheme") or {}).get("stride", 20))
    widths = {"dev": int((exam_m.get("dev_reps") or {}).get("default") or exam_m["reps"]), "guard": int(exam_m["reps"]),
              "train": int((exam_m.get("seeds") or {}).get("train_reps") or 0)}

    def offsets(tid: str, spec: dict, start: dict, pages0: dict | None = None) -> dict:
        out, pages = {}, {}
        for split, width in widths.items():
            if width <= 0:
                continue
            page = int((pages0 or {}).get(split) or 0)
            w = next_window(int(start.get(split, 0)), width, stride)
            if w is None:   # D81: the task's next page of blocks, from +0
                page += 1
                w = next_window(0, width, stride) if page <= FT.max_page(spec, split) - d90_reserved(m + 1, split) else None
            if w is None:
                raise Blocked(f"graduated task {tid}: no fresh {split} offsets left after +{int(start.get(split, 0)) - 1} "
                              f"(needs {width} within the stride {stride}, skipping D41's +16..+19) and no page left "
                              f"in the {split} range")
            out[split] = [w[0], w[1]]
            if page:
                pages[split] = page
        return {"offsets": out, **({"pages": pages} if pages else {})}

    tasks: dict = {}
    for tid, spec in sorted(((exam_m.get("graduated") or {}).get("tasks") or {}).items()):
        prev = spec.get("offsets") or {}
        tasks[tid] = {**{k: v for k, v in spec.items() if k not in ("pages", "train_repair")},   # D90: per lineage
                      **offsets(tid, spec, {k: int(v[1]) + 1 for k, v in prev.items()}, spec.get("pages"))}
    R = int(ft["reps"])
    for tid in ft["dev"]:
        spec = _task_spec(ft["tasks"][tid])
        tasks[tid] = {**spec, "from_lineage": m, "was": "first-time-dev", **offsets(tid, spec, {"dev": R})}
    released: dict[str, str] = {}
    rel = run_m / "heldout" / "tasks"
    scored = (run_m / "vault-ft-release.json").exists()
    if scored and rel.is_dir():
        for d in sorted(rel.iterdir()):
            if d.is_dir() and FT_TID.match(d.name) and (d / "task.json").is_file():
                spec = _task_spec(json.loads((d / "task.json").read_text()))
                tasks[d.name] = {**spec, "from_lineage": m, "was": "first-time-held-out", **offsets(d.name, spec, {})}
                released[d.name] = str(d)
    n_held = int((ft.get("split_draw") or {}).get("heldout") or 0)
    out = {"graduated": {"tasks": tasks}, "released": released, "carry": bool(n_held and not scored), "heldout": n_held}
    if n_held and not scored and not (run_m / "ended.json").exists():
        # D124: called before lineage m has ended (a pre-boundary model, e.g. lineage 10's of 17:19Z) this plan cannot know
        # whether m's final will score its held-out tasks: it models them as carried sealed, the driver's boundary may
        # graduate them instead (known set, cells and the first-time split all change), and the D52 ready-pool join
        # (ft_enough) runs after it and is not part of it. Said loudly so no model reads this as the boundary.
        out["provisional"] = (f"PROVISIONAL: lineage {m} has not ended (no {run_m / 'ended.json'}): its {n_held} held-out "
                              f"task(s) are modelled as carried sealed; if its final scores them they graduate into "
                              f"lineage {m + 1}'s known set instead and are released into tasks/ (their withdrawn or "
                              f"reserved ones then reach the ready pool); the D52 ready-pool join is not modelled here")
    return out


def ft_carried_block(exam_m: dict, carried: dict[str, dict]) -> dict | None:
    """Lineage m+1's first_time block from the tasks carried over (never scored), with m's draw and power settings; the
    lineage-specific pins (se_k: the known part's pre-registered SE) are dropped (recomputed at the freeze)."""
    if not carried:
        return None
    ft = exam_m.get("first_time") or {}
    power = {k: v for k, v in (ft.get("power") or {}).items() if k not in ("se_k", "se_k_heldout")}
    return {"tasks": dict(sorted(carried.items())), "dev_on_reps": ft.get("dev_on_reps", [0]),
            **({"draw": ft["draw"]} if ft.get("draw") else {}), **({"power": power} if power else {})}


def ft_settings(ft: dict) -> dict:
    """A first_time block's lineage-independent settings (D81): dev_on_reps, draw, power without the pinned SEs."""
    power = {k: v for k, v in (ft.get("power") or {}).items() if k not in ("se_k", "se_k_heldout")}
    return {**({"dev_on_reps": ft["dev_on_reps"]} if "dev_on_reps" in ft else {}),
            **({"draw": ft["draw"]} if ft.get("draw") else {}), **({"power": power} if power else {})}


def ft_draw_cfg(exam_n: dict, exam_m: dict) -> dict:
    """The first-time draw settings lineage n's freeze will use: lineage n's own `first_time.draw` (the hand-written
    exam), else lineage m's (carried forward, as ft_carried_block does), else none (the D44 defaults)."""
    return dict(((exam_n.get("first_time") or {}).get("draw")) or ((exam_m.get("first_time") or {}).get("draw")) or {})


def _famod():
    """stage/families.py of the checkout this driver runs from (D99 Era 2; stdlib only)."""
    _ftmod()
    from stage import families  # noqa: PLC0415
    return families


def _ftmod():
    """stage/firsttime.py of the checkout this driver runs from (stdlib only; the same code the freeze's Vault draw uses)."""
    import sys   # noqa: PLC0415
    repo = str(Path(__file__).resolve().parents[1])
    if repo not in sys.path:
        sys.path.insert(0, repo)
    from stage import firsttime  # noqa: PLC0415
    return firsttime


def ft_fallback(n: int, cfg: dict, n_ft: int, n_sealed: int) -> dict | None:
    """D72: the 3-task fallback when it applies at the boundary into lineage n: lineage 4+, the exam's
    `first_time.draw.fallback` (stage/firsttime.py check_fallback), fallback.min_tasks <= n_ft < draw.min_tasks, and a
    split that keeps every sealed carried task held out while leaving fallback.min_dev dev tasks (3 sealed carried and
    nothing fresh: no). None otherwise (the D44 / D52 paths, unchanged)."""
    if n < FT_FALLBACK_FROM_LINEAGE:
        return None
    FT = _ftmod()
    try:
        fb = FT.fallback(cfg, n_ft)
        if not fb:
            return None
        FT.split_sizes(n_ft, cfg, sealed=n_sealed if fb.get("sealed_carried") == "heldout" else 0)
    except FT.FirstTimeError:
        return None
    return fb


def merge_graduation(exam_n: dict, grad: dict, carried: dict[str, dict], exam_m: dict) -> dict:
    """exam_n with lineage m's graduated tasks and its carried first-time tasks (a hand-written exam keeps its own
    fresh first_time tasks and settings; the carried ones join them). A hand-written block without tasks (settings
    only, e.g. D72's `draw.fallback`) keeps its settings over lineage m's."""
    e = dict(exam_n)
    if e.get("first_time_carry") is not None and e.get("first_time_carry") == exam_m.get("first_time_carry"):
        e.pop("first_time_carry")      # a copy of lineage m's carry-over (D50): graduate() merges it, never copies it
    e["graduated"] = {**(e.get("graduated") or {}), "tasks": {**((e.get("graduated") or {}).get("tasks") or {}),
                                                             **grad["graduated"]["tasks"]}}
    if ft_drawn(e):   # a copy of m's drawn block (a generated exam) is never m+1's: m's tasks graduated, its draw is m's
        # D81: its settings carry (dev_on_reps, e.g. D80's [0, 1]; draw; power without the pinned SEs), as
        # ft_carried_block does, so a generated lineage keeps them when nothing is carried (the pool alone)
        e["first_time"] = ft_settings(e.pop("first_time"))
        if not e["first_time"]:
            e.pop("first_time")
    if carried:
        own = {k: v for k, v in (e.get("first_time") or {}).items() if k not in FT_DRAWN_KEYS}
        if own.get("tasks"):
            own["tasks"] = {**carried, **own["tasks"]}
            e["first_time"] = own
        else:
            e["first_time"] = {**ft_carried_block(exam_m, carried), **{k: v for k, v in own.items() if k != "tasks"}}
    return e


def ft_f(runs: list[dict]) -> float | None:
    """F: the scenario mean of valid first-time runs (RunScore.part == first_time); None without any."""
    by: dict[str, list[float]] = {}
    for r in runs or []:
        if r.get("part") == "first_time" and r.get("valid"):
            by.setdefault(r["scenarioId"], []).append(float(r["score"]))
    return sum(sum(v) / len(v) for v in by.values()) / len(by) if by else None


# A known defect of a lineage's first-time instrument, shown wherever its F appears (FIRST-TIME.md, STATUS, the ended
# summary, the `first-time-caveat` event the Ansible console reads), so the next lineage's F is never read as a trend
# jump against it (overseer, Nov 18).
FT_CAVEATS = {
    3: "kit bug: challenge recovery impossible, nominal-only F (tasks/kit routine.run() cleared the decision before "
       "_allowed() read it; fixed from lineage 4 behind an exam key)",
}
FT_CAVEAT_SHORT = {3: "nominal-only F: kit bug"}
# Nov 20 (overseer): lineage 5's F is near ceiling on its own batch, not the L7 goal (D83: F_ref is the yardstick)
FT_CAVEATS[5] = ("near-saturated F: an easy batch for the seed (3 of 4 tasks at 0.97-1.00 for the seed, only one task's "
                 "jam condition has room); F >= 0.90 here is not the lineage-7 goal (a fair, novel batch: D83)")
FT_CAVEAT_SHORT[5] = "near-saturated F: easy batch"
# Nov 20 (Hegemon, at the 5->6 boundary): lineage 6's batch is room-concentrated and box-hero-only
FT_CAVEATS[6] = ("room-concentrated batch: 7 of 11 dev tasks (and 4 of 8 held-out) in one room, the electrical stores "
                 "cage at night; every hero is a box mesh (the object axis is capped at boxes: procedural non-carton "
                 "heroes fail the dressed canary, D87 tests authored props)")
FT_CAVEAT_SHORT[6] = "cage-heavy, box heroes only"
FT_CAVEAT_READ = {3: "Read this lineage's F as nominal-only; never as a trend point against the next lineage's F.",
                  5: "Its generations move mostly on K and the one task with room; read F against F_ref (D83), never as "
                     "a trend point against another lineage's F.",
                  6: "Read F against F_ref (D83) and per room; a gain concentrated in the cage is a narrow gain."}


def pre_capacity_plan(n: int) -> tuple[dict, str | None, str | None]:
    """The pre-registered capacity plan for lineage n (D63/D64): lineages/lineage-n/capacity-plan.json, else the latest
    earlier lineage's (>= SPEED_FROM; Nov 20: lineage 5 had none and lost lineage 4's 70-lane floor), as
    (plan, path relative to the live checkout, sha256[:16]); ({}, None, None) when there is none."""
    for k in range(n, SPEED_FROM - 1, -1):
        f = LIVE / f"lineages/lineage-{k}/capacity-plan.json"
        if f.exists():
            try:
                return json.loads(f.read_text()), str(f.relative_to(LIVE)), hashlib.sha256(f.read_bytes()).hexdigest()[:16]
            except (OSError, ValueError):
                return {}, None, None
    return {}, None, None


def ft_caveat(run: Path) -> str | None:
    m = re.search(r"lineage-(\d+)$", str(run))
    return FT_CAVEATS.get(int(m.group(1))) if m else None


def ft_summary(run: Path, exam: dict) -> dict | None:
    """The lineage's first-time headline from the core's records: F dev of the seed at gen 0, of the current champion,
    and F held-out at the final (champion and seed). None without a drawn first_time block."""
    if not ft_drawn(exam):
        return None
    ft = exam["first_time"]
    g0 = jload(run / "evals" / "g0-dev.json", []) or []
    st = jload(run / "state.json", {}) or {}
    fin = jload(run / "final.json") or {}
    arms = fin.get("arms") or {}
    part = lambda a: ((arms.get(a) or {}).get("parts") or {}).get("first_time")  # noqa: E731
    d = ft.get("split_draw") or {}
    plan = ft.get("plan") or {}
    fb = ({"fallback": plan["fallback"], "fallback_note": plan.get("note", ""), "tol_f": plan.get("tol_f"),
           "mde80_f": plan.get("mde80_f")} if plan.get("fallback") else {})
    m = re.search(r"lineage-(\d+)$", str(run))
    ref = ft_ref(int(m.group(1))) if m else None
    rf = ({"f_ref": ref["f_ref"], "f_ref_cells": ref.get("cells"), "f_ref_valid": ref.get("valid"),
           "f_ref_at": ref.get("at")} if ref else {})
    e2 = {}
    if _famod().era2(exam):   # D99: per-family O/K/F of the current champion, the Era-1 line (and lineage n-1's)
        try:
            e2 = {"era2": _famod().summary(st.get("championRuns") or [], exam),
                  "era1_prev": _e2mod().era1_prev(run.parent, int(m.group(1)) - 1, exam) if m else None}
            ff = _e2mod().final_families(run, exam)   # after the final: held-out per family (released tokens)
            if ff:
                e2["era2_final"] = ff
        except Exception:  # noqa: BLE001 - reporting only
            e2 = {}
    return {**e2, "dev_tasks": len(ft.get("dev") or []), "heldout_tasks": int(d.get("heldout") or 0), "R": ft.get("reps"),
            "f_gen0": ft_f(g0), "f_champion": ft_f(st.get("championRuns") or []), "gen": st.get("gen"),
            "champion": (st.get("champion") or {}).get("id"),
            "f_heldout": part("champ-heldout"), "f_heldout_seed": part("seed-heldout"),
            **({"heldout_incomplete": final_incomplete_labels(fin)} if final_incomplete_labels(fin) else {}),
            **({"caveat": ft_caveat(run)} if ft_caveat(run) else {}), **fb, **rf}


def final_incomplete_labels(final: dict | None) -> dict[str, str]:
    """R2-AS4-A1 / R2-AS4-S1: {part: label} of the core's final.json `heldoutIncomplete` ("incomplete (47 of 48 paired
    static cells)", ...); {} for a complete final or none. The driver prints these labels, never a level."""
    inc = final.get("heldoutIncomplete") if isinstance(final, dict) else None
    if not isinstance(inc, dict):
        return {}
    return {str(k): str((v or {}).get("label") or "incomplete") if isinstance(v, dict) else "incomplete"
            for k, v in inc.items()}


def incomplete_text(labels: dict[str, str], final: dict | None = None) -> str:
    """The parts' labels, led by the core's final-level apparatus label when final.json has one (R2-AS4-S1)."""
    head = ((final or {}).get("finalIncomplete") or {}).get("label") if isinstance(final, dict) else None
    return "; ".join(([str(head)] if head else []) + [f"{k}: {v}" for k, v in sorted(labels.items())])


def ft_ref(n: int) -> dict | None:
    """D83: lineage n's F_ref record (REF_RESULTS/lineage-n.json, stage/refarm.py: the frozen reference on the
    lineage's first-time dev cells, L2 off), or None (absent, unreadable, a --fake stand-in). Never raises."""
    try:
        r = jload(REF_RESULTS / f"lineage-{int(n)}.json")
        if isinstance(r, dict) and isinstance(r.get("f_ref"), (int, float)) and not r.get("fake"):
            return r
    except Exception:  # noqa: BLE001 - reporting only
        pass
    return None


def _d(x, ref) -> str:
    """'+0.123' (x - ref), '' when either is missing."""
    return "" if x is None or ref is None else f"{float(x) - float(ref):+.3f}"


def _f(x) -> str:
    return "" if x is None else f"{float(x):.3f}"


FT_REF_HEAD = "F_ref dev (D83 frozen reference)"


def ft_table_with_ref(text: str) -> str:
    """D83: the lineage table of lineages/FIRST-TIME.md with an `F_ref dev` column right after `F dev, final champion`
    (every existing row keeps its content; the new cell is empty). A table that has it already is returned as is."""
    lines = text.splitlines()
    head = next((i for i, ln in enumerate(lines) if re.match(r"^\|\s*lineage\s*\|", ln)), None)
    if head is None or "F_ref" in lines[head]:
        return text
    cols = [c.strip() for c in lines[head].strip().strip("|").split("|")]
    at = next((k + 1 for k, c in enumerate(cols) if c.startswith("F dev, final champion")), 4)
    i = head
    while i < len(lines) and lines[i].startswith("|"):
        c = [x.strip() for x in lines[i].strip().strip("|").split("|")]
        while len(c) < len(cols):
            c.append("")
        c.insert(at, FT_REF_HEAD if i == head else ("---" if i == head + 1 else ""))
        lines[i] = "| " + " | ".join(c) + " |" if i != head + 1 else "|" + "|".join(c) + "|"
        i += 1
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")


def ft_cols(text: str) -> list[str]:
    head = next((ln for ln in text.splitlines() if re.match(r"^\|\s*lineage\s*\|", ln)), "")
    return [c.strip() for c in head.strip().strip("|").split("|")] if head else []


def sealed_completion_report(run: Path) -> dict | None:
    """R2-AS4-S2: the final report's completion counts, from RUN/heldout/completion-<arm>.json (stage/sealedcomplete.py
    writes one per final held-out arm): re-runs, recovered, still invalid, per arm and in all. None without a record."""
    arms = {}
    for tag in ("final-champ-heldout", "final-seed-heldout"):
        r = jload(run / "heldout" / f"completion-{tag}.json")
        if isinstance(r, dict):
            arms[tag] = {k: r.get(k) for k in ("retries", "recovered", "still_invalid", "expected_cell_nights",
                                               "launches", "rerun_wall_s", "by_family")}
    if not arms:
        return None
    tot = lambda k: sum(int(v.get(k) or 0) for v in arms.values())  # noqa: E731
    fam: dict[str, int] = {}
    for v in arms.values():   # v3 (Fable's condition): the re-runs per code family
        for f, k in (v.get("by_family") or {}).items():
            fam[f] = fam.get(f, 0) + int(k or 0)
    return {"rule": "R2-AS4-S2", "retries": tot("retries"), "recovered": tot("recovered"), "by_family": dict(sorted(fam.items())),
            "still_invalid": tot("still_invalid"), "launches": tot("launches"),
            "rerun_wall_s": round(sum(float(v.get("rerun_wall_s") or 0.0) for v in arms.values()), 3), "arms": arms}


def sealed_completion_line(sc: dict | None) -> str:
    if not sc:
        return ""
    return (f"- **Sealed completion** (R2-AS4-S2, one more scored attempt per missing or apparatus-invalid sealed cell-night, before scoring): "
            f"{sc['retries']} re-run(s), total re-run wall time {float(sc.get('rerun_wall_s') or 0.0):.1f} s, "
            f"{sc['recovered']} recovered, {sc['still_invalid']} still invalid"
            + (f"; re-runs by code family: {', '.join(f'{f} {k}' for f, k in sorted((sc.get('by_family') or {}).items()))}"
               if sc.get("by_family") else "") + ".\n")


def sealed_feed_release(run: Path) -> dict | None:
    """R2-AS4-S1 v3 (council Q1): once the core has written RUN/final.json, the sealed static-only final's withheld
    `shift-scored` success / strict go to the live feed (stage/staticcomplete.py release_feed: the private raw audit
    RUN/heldout/sealed-shift-audit.jsonl, appended unchanged but for `id` += ":released"). None without an audit
    file. Never raises (the receipt RUN/heldout/sealed-shift-released.json is the record; a failure is reported)."""
    try:
        from stage import staticcomplete as SCm  # noqa: PLC0415
        return SCm.release_feed(run)
    except Exception as e:  # noqa: BLE001 - never blocks the end of a lineage; release_feed is idempotent (re-run it)
        return {"error": f"{type(e).__name__}: {e}"[:300]}


def sealed_integrity_report(run: Path) -> dict | None:
    """R2-AS4-S1 v4 (the council's unknown-token rule): the counted integrity events of the final held-out arms
    (stage/staticcomplete.py integrity_report: RUN/heldout/integrity-<arm>.json). None without one. Never raises."""
    try:
        from stage import staticcomplete as SCm  # noqa: PLC0415
        return SCm.integrity_report(run)
    except Exception as e:  # noqa: BLE001 - reporting only
        return {"error": f"{type(e).__name__}: {e}"[:300]}


def sealed_integrity_line(ir: dict | None) -> str:
    if not ir:
        return ""
    if "error" in ir:
        return f"- **Integrity events** (R2-AS4-S1 v4): record unreadable ({ir['error']}).\n"
    from stage import staticcomplete as SCm  # noqa: PLC0415
    return f"- **Integrity events** (R2-AS4-S1 v4, the final is NOT ADOPTED, incomplete): {SCm.integrity_text(ir)}.\n"


def ft_withheld(s: dict) -> str | None:
    """v4 (Astra v3): a final that ran but is incomplete in ANOTHER part (core: every held-out part null) has no F
    level either; it is never "not scored (no final)" or "not run"."""
    inc = s.get("heldout_incomplete") or {}
    if inc and not inc.get("first_time") and s.get("f_heldout") is None:
        return ("withheld: the final ran once and is incomplete ("
                + "; ".join(f"{k}: {v}" for k, v in sorted(inc.items())) + "); no F level")
    return None


def ft_heldout_cell(s: dict, tag: str) -> str:
    """FIRST-TIME.md's held-out F cell: the value vs the seed, or the core's "incomplete" label (R2-AS4-S1)."""
    hi = (s.get("heldout_incomplete") or {}).get("first_time")
    if hi:
        return f"{hi}{tag}"
    if ft_withheld(s):
        return f"{ft_withheld(s)}{tag}"
    return f"{_f(s['f_heldout'])} (seed {_f(s.get('f_heldout_seed'))}){tag}" if s.get("f_heldout") is not None else ""


def first_time_row(text: str, n: int, s: dict) -> str:
    """lineages/FIRST-TIME.md with lineage n's row filled (tasks, F dev gen 0, F dev champion, F_ref dev (D83), F
    held-out; the target column is kept, and an F_ref cell is kept when this summary has none, e.g. a hand-written
    retro anchor). A missing row is added before the table ends."""
    text = ft_table_with_ref(text)
    tag = f" ({FT_CAVEAT_SHORT.get(n, 'caveat')})" if s.get("caveat") else ""
    fref = (f"{_f(s['f_ref'])} ({s.get('f_ref_valid')}/{s.get('f_ref_cells')} cells; F − F_ref "
            f"{_d(s.get('f_champion'), s['f_ref']) or '-'} champion, {_d(s.get('f_gen0'), s['f_ref']) or '-'} seed)"
            if s.get("f_ref") is not None else None)
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if re.match(rf"^\|\s*{n}\s*\|", ln):
            old = [c.strip() for c in ln.strip().strip("|").split("|")]
            while len(old) < 8:
                old.append("")
            cells = [str(n), f"{s['dev_tasks']} / {s['heldout_tasks']} (R {s['R']})",
                     (_f(s.get("f_gen0")) + tag if s.get("f_gen0") is not None else ""),
                     (f"{_f(s['f_champion'])} (gen {s.get('gen')}, `{s.get('champion')}`){tag}" if s.get("f_champion") is not None else ""),
                     fref if fref is not None else old[4],
                     ft_heldout_cell(s, tag)]
            note = old[7] if old[7] and not old[7].startswith("pending") else "driver-written (scripts/lineages.py)"
            if s.get("caveat") and s["caveat"][:24].lower() not in note.lower():
                note = f"**{s['caveat']}**. {note}"
            if s.get("fallback") and "D72" not in note:
                note = f"**{s['fallback']} fallback: {s.get('fallback_note', '')}**. {note}"
            lines[i] = "| " + " | ".join(cells + [old[6], note]) + " |"
            return "\n".join(lines) + "\n"
    cells = [str(n), f"{s['dev_tasks']} / {s['heldout_tasks']} (R {s['R']})",
             (_f(s.get("f_gen0")) + tag if s.get("f_gen0") is not None else ""),
             (f"{_f(s['f_champion'])} (gen {s.get('gen')}, `{s.get('champion')}`){tag}" if s.get("f_champion") is not None else ""),
             fref or "",
             ft_heldout_cell(s, tag)]
    # the end of the lineage table (the first table, headed "| lineage |"), never a later table in the file
    head = next((i for i, ln in enumerate(lines) if re.match(r"^\|\s*lineage\s*\|", ln)), None)
    if head is None:
        last = max(i for i, ln in enumerate(lines) if ln.startswith("|"))
    else:
        last = head
        while last + 1 < len(lines) and lines[last + 1].startswith("|"):
            last += 1
    lines.insert(last + 1, "| " + " | ".join(cells + ["", "driver-written (scripts/lineages.py)"]) + " |")
    return "\n".join(lines) + "\n"


def trend_line(text: str) -> str:
    """'F held-out by lineage: 3 0.412, 4 0.530; target 0.90 by lineage 7 (+0.10 per lineage)' from FIRST-TIME.md."""
    pts = []
    k = next((i for i, c in enumerate(ft_cols(text)) if c.startswith("F held-out")), 4)
    for ln in text.splitlines():
        c = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(c) > k and c[0].isdigit() and c[k]:
            n = int(c[0])
            pts.append(f"{c[0]} {c[k].split(' ')[0]}" + (f" ({FT_CAVEAT_SHORT[n]})" if n in FT_CAVEAT_SHORT else ""))
    return ("F held-out by lineage: " + (", ".join(pts) if pts else "none yet")
            + "; target ≥ 0.90 on first-time-held-out by lineage 7, ≥ +0.10 per lineage (a target, not a gate)")


INTRO_OPEN, INTRO_CLOSE = "<!-- lineages.py: what changed -->", "<!-- /lineages.py -->"


def strip_budget(t: str) -> str:
    """D101 (no budget): a rule template's budget sentences out: the `**Budget:** ...` sentence (up to its paragraph's
    end or the next bold label), and `--max-usd N` / `{{MAX_USD}}` and the honest budget stop in the Stops list."""
    t = re.sub(r" ?\*\*Budget:\*\*.*?(?=(?: \*\*[A-Z][^*]*:\*\*| \(Generated from|\n\n|$))", "", t, flags=re.S)
    t = re.sub(r"`--max-usd (?:\{\{MAX_USD\}\}|\d+(?:\.\d+)?)`(?: \(GPU \+ tokens[^)]*\))?,? ?", "", t)
    t = re.sub(r"the honest(?:-total)? budget stop \(D38\),? ?", "", t)
    return t


def generated_rule(template: str, m: int, n: int, exam_m: dict, exam_n: dict, seed_desc: str) -> str:
    """Lineage n's rule template from lineage m's: the number, what changed (the exam diff), the seed. No budget
    (D101): lineage m's budget sentences are dropped (strip_budget)."""
    t = re.sub(rf"\b([Ll]ineage) {m}\b", rf"\g<1> {n}", template)
    t = t.replace(f"lineage-{m}.json", f"lineage-{n}.json")
    t = strip_budget(t)
    t = t.replace("Pre-registered {{REGISTERED_AT}} by Hegemon,",
                  "Pre-registered {{REGISTERED_AT}} by Hegemon (the lineage driver, `scripts/lineages.py`),")
    diff = exam_diff(exam_m, exam_n)
    if diff:
        intro = (f"Lineage {n} runs lineage {m}'s instrument with these exam changes (`pack/exams/lineage-{m}.json` → "
                 f"`pack/exams/lineage-{n}.json`):\n\n" + "\n".join(f"- {d}" for d in diff) + "\n\n")
        if exam_n.get("_doc"):
            intro += f"The exam's own notes (`_doc`): {exam_n['_doc']}\n\n"
    else:
        intro = f"Lineage {n} runs lineage {m}'s instrument unchanged (same task, conditions, profiles, reps and seeds). "
    intro += (f"The Vault draws a fresh held-out set. **Seed:** {seed_desc}. No budget (D101). "
              f"(Generated from lineage {m}'s rule by the lineage driver at the lineage-{m} boundary.)")
    block = f"{INTRO_OPEN}\n{intro}\n{INTRO_CLOSE}"
    if INTRO_OPEN in t and INTRO_CLOSE in t:
        t = t[:t.index(INTRO_OPEN)] + block + t[t.index(INTRO_CLOSE) + len(INTRO_CLOSE):]
    elif (sec := re.search(r"(?m)^## What is measured\n\n", t)):
        end = t.find("\n\n", sec.end())
        t = t[:sec.end()] + block + (t[end:] if end >= 0 else "\n")
    else:
        first = t.find("\n## ")
        t = (t[:first] + "\n\n## What changed\n\n" + block + "\n" + t[first:]) if first >= 0 else t + "\n\n" + block + "\n"
    t = t.replace("the next lineage starts from the champion's harness and its night's library.",
                  "the next lineage starts from the champion's harness and its night's library (the first of the "
                  "champion's nights, in night order, that shipped a new library; else the library its round started "
                  "from).")
    return t


# ------------------------------------------------------------------------------------------------ boundary checklist (D104)
# Generation 1's required candidates, asked of the pack itself (Pack.requiredDrafts: D78's start library, D92's carries).
REQUIRED_JS = r"""
import { readFileSync } from "node:fs";
const pack = (await import(process.env.JH_REQ_PACK)).default();
const champion = JSON.parse(readFileSync(process.env.JH_REQ_CHAMPION, "utf8"));
const harness = pack.domains.find((d) => d.name === "harness");
const drafts = pack.requiredDrafts && harness
  ? await pack.requiredDrafts({ generation: 1, domain: harness, champion, runDir: process.env.JH_REQ_RUN }) : [];
const start = (t) => { try { return JSON.parse(t).start ?? null; } catch { return null; } };
console.log("JH-REQUIRED " + JSON.stringify(drafts.map((d) => ({ label: d.label,
  start: start(d.files["start-library.json"]), changed: Object.keys(d.files).filter((p) => d.files[p] !== champion[p]) }))));
"""
# The exam-conformance HOST rows (stage/conformance.py host_checks: the in-process readers + compiled_checks, no box)
CONFORMANCE_PY = r"""
import json, sys
from pathlib import Path
from stage import conformance as C
p = Path(sys.argv[1])
rows = C.host_checks(p, json.loads(p.read_text()), Path(sys.argv[2]))
print("JH-CONFORMANCE " + json.dumps(rows, default=str))
"""
# D106 (Nov 24): the night's use-time checks on the exam with the real sets it names, exactly as the night and the
# skills' data readers call them (night.framesextra populate's admission, the trainset's per-cell rule on every day-shift
# train cell, vlm.data.multiscene_examples, the vla key). An ImportError is the checker's own failure (ok None).
USETIME_PY = r"""
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
exam = json.loads(p.read_text())
rows = []
def row(key, ok, have, want="ok"):
    rows.append({"where": "use-time", "key": key, "want": want, "have": have, "ok": ok})
def fail(key, e):
    row(key, None if isinstance(e, ImportError) else False, f"{type(e).__name__}: {e}"[:300])
night = exam.get("night") or {}
fx = night.get("frames_extra")
if fx:
    k = "night.frames_extra (night.framesextra.populate: set, admitted_rows, pick)"
    try:
        from night import framesextra as FX
        from data.multiscene import build as MB, leak as ML
        key = FX.check_key(fx)
        d = MB.find_set(key["set"])
        if MB.set_sha(d) != key["set"]:
            raise ML.LeakError(f"{d}: not the exam's set {key['set'][:16]}")
        man, all_rows = MB.load_set(d)
        keep, gone = ML.admitted_rows(all_rows, exam)
        picked = FX.pick(keep, key)
        row(k, len(picked) > 0, f"set {key['set'][:12]}: {len(all_rows)} rows, {len(keep)} admitted, left out "
            f"{json.dumps(gone, default=str)[:120]}, {len(picked)} picked")
    except Exception as e:  # noqa: BLE001 - LeakError or any other stop of the night
        fail(k, e)
if night.get("gpu_train"):
    k = "night.gpu_train trainset (night.trainset.check_key + cell_problem of every day-shift train cell)"
    try:
        from night import trainset as TS
        from stage import round as R
        TS.check_key(night["gpu_train"])
        cells = R.train_cells()
        bad = [w for c in cells if (w := TS.cell_problem(c, exam))]
        row(k, not bad, f"{len(cells)} train cells, {len(bad)} refused" + (f": {bad[:3]}" if bad else ""))
    except Exception as e:  # noqa: BLE001 - LeakError or any other stop of the night
        fail(k, e)
vk = exam.get("vlm")
if vk and (vk.get("data") or {}).get("multiscene_set"):
    k = "vlm data multiscene_set (vlm.data.multiscene_examples)"
    try:
        from vlm import data as VD
        ex, cells, info = VD.multiscene_examples(vk, exam)
        row(k, len(ex) > 0, f"{len(ex)} examples from {len(cells)} cells")
    except Exception as e:  # noqa: BLE001 - LeakError or any other stop of the night
        fail(k, e)
if exam.get("vla"):
    k = "vla key (vla.key.check_key)"
    try:
        from vla import key as VK
        VK.check_key(exam["vla"])
        row(k, True, "ok")
    except Exception as e:  # noqa: BLE001 - LeakError or any other stop of the night
        fail(k, e)
print("JH-USETIME " + json.dumps(rows, default=str))
"""



def tree_files(d: Path) -> dict[str, str]:
    return {p.relative_to(d).as_posix(): p.read_text(errors="replace") for p in sorted(d.rglob("*")) if p.is_file()
            and "__pycache__" not in p.parts}


def library_ancestry(seed: dict, runs: Path | None = None) -> list[tuple[str, str | None]]:
    """(path, recorded sha or None) of a seed library and every library it was made from, by the records only (no
    hashing): the touch graft's base (seed.touch), a lineage's seed-library.json (`library`, `touch.base`), and the
    round.json whose library_out(s) it is (-> library_in; its start_library's sha when the round started from it)."""
    runs = runs or RUNS
    made_from: dict[str, list[tuple[str, str | None]]] = {}
    for rj in sorted(runs.glob("lineage-*/rounds/*/round.json")):
        r = jload(rj, {}) or {}
        lin = r.get("library_in")
        if not lin:
            continue
        sl = r.get("start_library") or {}
        sha = sl.get("library_sha") if sl.get("library") == lin else None
        for out in {*(r.get("library_outs") or []), r.get("library_out")} - {None, lin}:
            made_from.setdefault(str(out), []).append((str(lin), sha))
    out: list[tuple[str, str | None]] = []
    todo: list[tuple[str, str | None]] = [(str(seed.get("library") or ""), seed.get("library_sha"))]
    if (seed.get("touch") or {}).get("base"):
        todo.append((str(seed["touch"]["base"]), seed["touch"].get("base_sha")))
    seen: set[str] = set()
    while todo:
        p, sha = todo.pop(0)
        if not p or p in seen:
            continue
        seen.add(p)
        out.append((p, sha))
        pp = Path(p)
        if pp.name == "seed-library" and (pp.parent / "seed-library.json").exists():
            s = jload(pp.parent / "seed-library.json", {}) or {}
            todo.append((str(s.get("library") or ""), s.get("library_sha")))
            if (s.get("touch") or {}).get("base"):
                todo.append((str(s["touch"]["base"]), s["touch"].get("base_sha")))
        man = jload(pp.with_name(pp.name + ".json")) if pp.name.startswith("jl-touch-") else None
        if isinstance(man, dict) and (man.get("base") or {}).get("dir"):
            todo.append((str(man["base"]["dir"]), man["base"].get("library_sha")))
        todo.extend(made_from.get(p, []))
    return out


def descends_from(ancestry: list[tuple[str, str | None]], choice: dict) -> bool:
    """Does a library with this ancestry descend from (or equal) a start-library choice {library_sha, jane_lib}?"""
    want = str(choice.get("library_sha") or "")
    jl = str(choice.get("jane_lib") or "")[:8]
    for p, sha in ancestry:
        if want and sha and len(sha) >= 8 and (want.startswith(sha) or sha.startswith(want)):
            return True
        if jl and Path(p).name.startswith(f"jl-seed-{jl}-"):
            return True
    return False


def required_lines(drafts: list[dict], exam: dict, seed: dict, runs: Path | None = None) -> list[str]:
    """The boundary checklist's lines for generation 1's required candidates (D104)."""
    if not drafts:
        return ["generation 1 required candidates: none"]
    anc = library_ancestry(seed, runs)
    lines = [f"generation 1 required candidates ({len(drafts)}):"]
    for d in drafts:
        ch = d.get("start")
        if not ch:
            lines.append(f"  - {d.get('label')}: no start library (changes {', '.join(d.get('changed') or []) or '-'})")
            continue
        rec = ((exam.get("start_library") or {}).get("choices") or {}).get(ch) or {}
        sha = str(rec.get("library_sha") or "?")[:8]
        desc = descends_from(anc, rec)
        lines.append(f"  - {d.get('label')}: start library {ch} `{sha}`; the seed library `{seed.get('library_sha', '?')}` "
                     + ("DESCENDS from it: this candidate discards the seed's learned library (D104)" if desc else
                        "does not descend from it"))
    return lines


REFREEZE_KEEP = ("planned", "checkout", "seed", "previous")   # lineage n's driver.json keys the boundary wrote
REFREEZE_POP = ("frozen", "freeze_rc", "freeze_at", "freeze_tail", "live_commit")   # lineage m's boundary freeze fields


@contextlib.contextmanager
def tick_lock(wait_s: float = 0, enabled: bool = True):
    """DRIVER_DIR/tick.lock: one driver tick or one `refreeze` at a time (flock). Yields True when held; with wait_s 0
    a busy lock yields False at once (the loop skips that tick). enabled=False (dry runs): nothing is created."""
    if not enabled:
        yield False
        return
    DRIVER_DIR.mkdir(parents=True, exist_ok=True)
    with open(DRIVER_DIR / "tick.lock", "a+") as f:
        t_end = time.time() + wait_s
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() >= t_end:
                    yield False
                    return
                time.sleep(1)
        try:
            yield True
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


class Blocked(Exception):
    """A step cannot proceed without a human (or time): LAST.md says BLOCKED; the driver retries hourly."""


class ArchiveBlocked(Blocked):
    """jh-archive-gate: lineage m's archive is not verified yet. LAST.md says BLOCKED like any Blocked, but the boundary
    re-checks it every tick (gated() does not hold it for an hour) and, once step 6 ran, checks it before anything else."""


class Wait(Exception):
    """A step waits on something that is running."""


# ------------------------------------------------------------------------------------------------ the world (effects)
class World:
    """Every side effect goes through here. dry=True prints what it would do and does nothing."""

    def __init__(self, dry: bool = False, out=print):
        self.dry, self.out = dry, out

    # ---- clocks and units
    def now(self) -> float:
        return time.time()

    def systemctl(self, *args: str, timeout: int = 30) -> subprocess.CompletedProcess:
        env = {**os.environ, "XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")}
        return subprocess.run(["timeout", str(timeout), "systemctl", "--user", "--no-pager", *args],
                              capture_output=True, text=True, env=env)

    def unit_active(self, unit: str) -> bool:
        # list-units, not is-active: querying a collected transient unit by name makes systemd log a load failure
        return bool(self.active_units(unit if unit.endswith(".service") else unit + ".service"))

    def active_units(self, *patterns: str) -> list[str]:
        r = self.systemctl("list-units", "--state=active,activating,deactivating,reloading", "--no-legend", "--plain",
                           *patterns)
        return [ln.split()[0] for ln in r.stdout.splitlines() if ln.strip()]

    def unit_show(self, unit: str) -> dict:
        r = self.systemctl("show", unit, "-p", "ExecStart", "-p", "WorkingDirectory", "-p", "InvocationID",
                           "-p", "ActiveState", "-p", "ExecMainStartTimestamp", "-p", "Environment")
        return dict(ln.split("=", 1) for ln in r.stdout.splitlines() if "=" in ln)

    def unit_exists(self, unit: str) -> bool:
        r = self.systemctl("cat", unit)
        return r.returncode == 0

    # ---- commands
    def sh(self, cmd: list[str], timeout: int, cwd: Path | None = None, env: dict | None = None,
           mutating: bool = True) -> subprocess.CompletedProcess:
        if self.dry and mutating:
            self.out(f"  WOULD run: {' '.join(cmd)}" + (f"   (cwd {cwd})" if cwd else ""))
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return subprocess.run(["timeout", str(timeout), *cmd], cwd=cwd, capture_output=True, text=True,
                              env={**os.environ, **GIT_ENV, **(env or {})})

    def git(self, repo: Path, *args: str, timeout: int = 60, mutating: bool = True) -> subprocess.CompletedProcess:
        return self.sh(["git", "-C", str(repo), *args], timeout, mutating=mutating)

    def lineage_sh(self, args: list[str], timeout: int = 60, env: dict | None = None) -> subprocess.CompletedProcess:
        return self.sh(["bash", str(LIVE / "scripts/lineage.sh"), *args], timeout, cwd=LIVE,
                       env={"AWS_PROFILE": "exowatt-sso", "AWS_PAGER": "", **(env or {})})

    def freeze(self, n: int, env: dict, log: Path) -> int:
        """scripts/freeze.sh N from the live checkout, as a transient unit (it survives a driver restart)."""
        cmd = ["systemd-run", "--user", f"--unit=jh-freeze-lineage-{n}", "--collect", "--wait", "--quiet",
               f"--working-directory={LIVE}", "-p", "CPUQuota=200%", "-p", "MemoryMax=4G",
               f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}",
               *[f"--setenv={k}={v}" for k, v in {"AWS_PROFILE": "exowatt-sso", "AWS_PAGER": "",
                                                    "GIT_TERMINAL_PROMPT": "0", "PATH": os.environ.get("PATH", ""),
                                                    "HOME": str(HOME), **env}.items()],
               "bash", str(LIVE / "scripts/freeze.sh"), str(n)]
        return self.sh(cmd, 2400).returncode

    def old_bundle_purge(self, n: int, log: Path) -> int:
        """D108 rule 7 (exam task_packages per_cell, lineage 10+): the lineage campaign's old box bundles (every earlier
        lineage's, no --keep-want) go before lineage n's generation-0 gate, else the per-cell conformance row reports
        them as history. `stage purge-packages --campaign jh-l1` from the live checkout. Never blocks: rc to the log."""
        exam = LIVE / f"pack/exams/lineage-{n}.json"
        if self.dry:
            self.out("  WOULD run: python3 -m stage purge-packages --campaign jh-l1 (no --keep-want)")
            return 0
        r = self.sh(["python3", "-m", "stage", "purge-packages", "--campaign", "jh-l1"], 3600, cwd=LIVE,
                    env={"JH_EXAM": str(exam)})
        with open(log, "a") as f:
            f.write(f"{iso(self.now())} lineages: D108 rule 7 old-bundle purge (jh-l1, no --keep-want) rc "
                    f"{r.returncode}\n{r.stdout}{r.stderr}")
        return r.returncode

    def sealed_purge(self, n: int, log: Path) -> int:
        """D108 rule 12: `stage purge-packages --all --sealed-all <the frozen exam>` from the live checkout (every task any
        lineage exam holds sealed and none examined, this exam's included; Hegemon 20:58Z (a)), then the same with
        --verify (exit 0 only when no running box holds a sealed task's dir or file). Lines appended to log."""
        exam = LIVE / f"pack/exams/lineage-{n}.json"
        if self.dry:   # a dry tick only says it (the --verify listing would reach every running box)
            self.out(f"  WOULD run: python3 -m stage purge-packages --all --sealed-all {exam} (then --verify)")
            return 0
        rc = 0
        for extra in ([], ["--verify"]):
            # Hegemon 20:58Z (a): every lineage's still-sealed tasks (stage.cellpkg.sealed_all, what a lane box's sealed
            # gate removes), not only the new exam's (--sealed-of)
            r = self.sh(["python3", "-m", "stage", "purge-packages", "--all", "--sealed-all", str(exam), *extra], 3600,
                        cwd=LIVE, mutating=not extra)
            with open(log, "a") as f:
                f.write(f"{iso(self.now())} lineages: D108 rule 12 purge-packages {' '.join(extra) or '(remove)'} rc "
                        f"{r.returncode}\n{r.stdout}{r.stderr}")
            rc = r.returncode
            if rc not in (0, 1):   # 3: a lane box refused (a live process uses a sealed task): stop at once
                return rc
        return rc

    def core_digest(self, n: int) -> str | None:
        exam = LIVE / f"pack/exams/lineage-{n}.json"
        r = self.sh(["node", str(CORE), "domains", "--pack", str(LIVE / "pack")], 180, cwd=LIVE,
                    env={"JH_EXAM": str(exam if exam.exists() else LIVE / "pack/exam.json")}, mutating=False)
        m = re.search(r"^pack jane: exam ([0-9a-f]{16}) ", r.stdout, re.M)
        return m.group(1) if m else None

    def archive_script(self) -> Path:
        """The newer (mtime) of the live checkout's scripts/archive.sh and the pinned archive/bin/archive.sh: the archive
        units' own rule (a fix is pinned at once; the live checkout takes over when it pulls a newer copy)."""
        f, p = LIVE / "scripts/archive.sh", ARCHIVE_DIR / "bin/archive.sh"
        try:
            if p.exists() and (not f.exists() or p.stat().st_mtime > f.stat().st_mtime):
                return p
        except OSError:
            pass
        return f

    def archive_limit(self, m: int, kind: str = "sync") -> int:
        """RuntimeMaxSec for lineage m's end sync (kind 'sync') or verifier ('verify'): scripts/fit_timeouts.py next to
        this file (max(4 h, 3 x predicted) from archive.log and INDEX.json); ARCHIVE_LIMIT_FALLBACK_S if it cannot."""
        import importlib.util   # noqa: PLC0415
        try:
            spec = importlib.util.spec_from_file_location("fit_timeouts", Path(__file__).resolve().parent / "fit_timeouts.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return int(mod.limit_for(m, root=RUNS.parent, adir=ARCHIVE_DIR, kind=kind))
        except Exception:  # noqa: BLE001 - a limit is never a reason not to sync
            return ARCHIVE_LIMIT_FALLBACK_S

    def archive_sync(self, m: int) -> str:
        sh_ = self.archive_script()
        if not sh_.exists():
            return "scripts/archive.sh absent: skipped"
        unit = f"jh-archive-lineage-{m}-end"
        limit = self.archive_limit(m)
        # jh-archive-gate: an explicit RuntimeMaxSec (a hung sync ends; archive.sh health reports it), and
        # JH_ARCHIVE_SCOPED=1 so archive.sh stays in this unit's cgroup (no own scope that the limit would not reach)
        r = self.sh(["systemd-run", "--user", f"--unit={unit}", "--collect", "--quiet", "-p", "CPUQuota=100%",
                     "-p", "Nice=19", "-p", "MemoryMax=4G", "-p", f"RuntimeMaxSec={limit}",
                     f"--setenv=PATH={os.environ.get('PATH', '')}", "--setenv=AWS_PROFILE=exowatt-sso",
                     "--setenv=JH_ARCHIVE_SCOPED=1",
                     "bash", str(sh_), "sync", "--lineage", f"lineage-{m}", "--reason", f"lineage-{m}-end"], 60)
        return (f"archive sync started ({unit}, RuntimeMaxSec={limit})" if r.returncode == 0
                else f"archive sync failed to start: {r.stderr[-300:]}")

    def archive_verify(self, m: int, attempt: int, out: Path) -> str:
        """jh-archive-gate: archive/bin/verify_sums.py --lineage m --stamp as a transient unit of its own (a fresh name per
        attempt and no --collect, so a failed run stays visible to `archive.sh health` until a human clears it), with an
        explicit RuntimeMaxSec. Resumable: the same out dir re-hashes only what was not ok."""
        tool = ARCHIVE_DIR / "bin/verify_sums.py"
        if not tool.exists():
            return f"not started: {tool} missing"
        unit = f"jh-archive-verify-lineage-{m}-{attempt}"
        limit = self.archive_limit(m, "verify")
        r = self.sh(["systemd-run", "--user", f"--unit={unit}", "--quiet", "-p", "CPUQuota=100%", "-p", "Nice=19",
                     "-p", "MemoryMax=2G", "-p", f"RuntimeMaxSec={limit}",
                     f"--setenv=PATH={os.environ.get('PATH', '')}", "--setenv=AWS_PROFILE=exowatt-sso",
                     "python3", str(tool), "--lineage", str(m), "--out", str(out), "--stamp",
                     *[x for f in ARCHIVE_ALLOW for x in ("--live-allow", f)]], 60)
        return (f"verifier started ({unit}, RuntimeMaxSec={limit})" if r.returncode == 0
                else f"verifier failed to start: {(r.stderr or r.stdout)[-300:]}")

    def archive_refresh(self, m: int, attempt: int) -> str:
        """jh-archive-gate: archive/bin/verify_refresh.py --lineage m (every file changed since the stamp's verification
        is an allow-listed driver file or re-verified against S3; result in the stamp's `refresh`), its own transient
        unit (fresh name, no --collect), RuntimeMaxSec 2 h."""
        tool = ARCHIVE_DIR / "bin/verify_refresh.py"
        if not tool.exists():
            return f"not started: {tool} missing"
        unit = f"jh-archive-refresh-lineage-{m}-{attempt}"
        r = self.sh(["systemd-run", "--user", f"--unit={unit}", "--quiet", "-p", "CPUQuota=100%", "-p", "Nice=19",
                     "-p", "MemoryMax=1G", "-p", "RuntimeMaxSec=7200",
                     f"--setenv=PATH={os.environ.get('PATH', '')}", "--setenv=AWS_PROFILE=exowatt-sso",
                     "python3", str(tool), "--lineage", str(m), *[x for f in ARCHIVE_ALLOW for x in ("--allow", f)]], 60)
        return (f"refresh started ({unit})" if r.returncode == 0
                else f"refresh failed to start: {(r.stderr or r.stdout)[-300:]}")

    def procs(self) -> list[list[str]]:
        """argv of every process (read-only, /proc)."""
        out = []
        for d in os.listdir("/proc"):
            if d.isdigit():
                try:
                    out.append(Path(f"/proc/{d}/cmdline").read_bytes().decode(errors="replace").split("\0"))
                except OSError:
                    continue
        return out

    def vault_ft_carry(self, m: int, stage: Path) -> list[str]:
        """`python -m vault ft-carry` (D44): lineage m's never-scored first-time held-out packages into stage/tasks/, its
        first-time digest + Vault log updated in stage/digests/ (copies from origin/main). Returns the carried TIDs."""
        if self.dry:
            self.out(f"  WOULD run: python3 -m vault --digests {stage / 'digests'} ft-carry --lineage {m} --dest {stage / 'tasks'}")
            return []
        r = self.sh(["python3", "-m", "vault", "--digests", str(stage / "digests"), "ft-carry", "--lineage", str(m),
                     "--dest", str(stage / "tasks")], 600, cwd=LIVE, env={"AWS_PROFILE": "exowatt-sso", "AWS_PAGER": ""})
        if r.returncode:
            raise Blocked(f"vault ft-carry of lineage {m} failed (rc {r.returncode}): {(r.stderr or r.stdout)[-300:]}")
        return [x for x in r.stdout.strip().rsplit(": ", 1)[-1].split(",") if FT_TID.match(x)]

    def fleet_reach(self, campaign: str, lanes: int) -> tuple[int | None, str]:
        """D63: the campaign's spot-reachable Isaac lanes today (`fleet plan`, read-only, from the live checkout)."""
        return _capacity_plan().fleet_reach(campaign, lanes, cwd=LIVE)

    def warm_up(self, n: int, campaign: str, lanes: int, od: dict | None = None) -> str:
        """D63 warm pool: `fleet up` of the lineage's campaign to its planned lanes, as a transient unit (spot only, the
        fleet's own rules: own tag-owned boxes, shutoff-at, health gate; never a quota request). `od` (D64 on-demand
        fill): {regions}: spot first, then on-demand G in those regions within the quota headroom. No dollar cap
        (D101)."""
        unit = f"jh-warm-lineage-{n}"
        log = FLEET_DIR / "warm.log"
        odargs = ["--on-demand-ok", *[x for reg in od.get("regions") or () for x in ("--od-region", reg)]] if od else []
        r = self.sh(["systemd-run", "--user", f"--unit={unit}", "--collect", "--quiet", f"--working-directory={LIVE}",
                     "-p", "CPUQuota=100%", "-p", "MemoryMax=1G", "-p", "Nice=10",
                     f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}",
                     f"--setenv=PATH={os.environ.get('PATH', '')}", f"--setenv=HOME={HOME}",
                     "--setenv=AWS_PROFILE=exowatt-sso", "--setenv=AWS_PAGER=", "--setenv=GIT_TERMINAL_PROMPT=0",
                     "timeout", "2400", "python3", "-m", "fleet", "up", "--campaign", campaign, "--lanes", str(lanes),
                     "--hours", str(WARM_HOURS), "--approve", *odargs], 60)
        return f"started {unit}" if r.returncode == 0 else f"{unit} failed to start: {(r.stderr or r.stdout)[-300:]}"

    def warm_up_types(self, n: int, campaign: str, lanes: int, types: list[str], kind: str) -> str:
        """D122 addendum item 2 (gpu_kinds): `fleet up` restricted to one GPU kind's instance types (`--type`), so the
        boxes it starts are of that kind; `lanes` = the campaign's lanes now + the kind's missing lanes (fleet up's
        --lanes is the campaign's total). Its own transient unit, spot only, the fleet's own rules (as warm_up)."""
        unit = f"jh-warm-lineage-{n}-kind-{kind}"
        log = FLEET_DIR / "warm.log"
        r = self.sh(["systemd-run", "--user", f"--unit={unit}", "--collect", "--quiet", f"--working-directory={LIVE}",
                     "-p", "CPUQuota=100%", "-p", "MemoryMax=1G", "-p", "Nice=10",
                     f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}",
                     f"--setenv=PATH={os.environ.get('PATH', '')}", f"--setenv=HOME={HOME}",
                     "--setenv=AWS_PROFILE=exowatt-sso", "--setenv=AWS_PAGER=", "--setenv=GIT_TERMINAL_PROMPT=0",
                     "timeout", "2400", "python3", "-m", "fleet", "up", "--campaign", campaign, "--lanes", str(lanes),
                     *[x for t in types for x in ("--type", t)], "--hours", str(WARM_HOURS), "--approve"], 60)
        return f"started {unit}" if r.returncode == 0 else f"{unit} failed to start: {(r.stderr or r.stdout)[-300:]}"

    def fleet_reach_od(self, campaign: str, lanes: int, regions) -> tuple:
        """D64: (spot lanes, {lanes_on_demand, usd_h_on_demand}, source) toward `lanes` (`fleet plan`, read-only)."""
        return _capacity_plan().fleet_reach_od(campaign, lanes, tuple(regions), cwd=LIVE)

    def fleet_down_box(self, n: int, box_id: str) -> str:
        """D64: stop one of the campaign's on-demand boxes (`fleet down --box`: the fleet's guard and its D18 rules; a
        stopped box keeps its disk), as a transient unit."""
        unit = f"jh-warm-release-{n}-{box_id}"
        log = FLEET_DIR / "warm.log"
        r = self.sh(["systemd-run", "--user", f"--unit={unit}", "--collect", "--quiet", f"--working-directory={LIVE}",
                     "-p", "CPUQuota=100%", "-p", "MemoryMax=1G", "-p", "Nice=10",
                     f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}",
                     f"--setenv=PATH={os.environ.get('PATH', '')}", f"--setenv=HOME={HOME}",
                     "--setenv=AWS_PROFILE=exowatt-sso", "--setenv=AWS_PAGER=", "--setenv=GIT_TERMINAL_PROMPT=0",
                     "timeout", "1200", "python3", "-m", "fleet", "down", "--box", box_id], 60)
        return f"started {unit}" if r.returncode == 0 else f"{unit} failed to start: {(r.stderr or r.stdout)[-300:]}"

    def enable_archive_path(self, n: int) -> str:
        if not self.unit_exists("jh-archive-boundary@.path"):
            return "jh-archive-boundary@.path absent: skipped"
        r = self.sh(["systemctl", "--user", "enable", "--now", f"jh-archive-boundary@lineage-{n}.path"], 60)
        return f"enabled jh-archive-boundary@lineage-{n}.path" if r.returncode == 0 else f"enable failed: {r.stderr[-300:]}"

    # ---- files
    def write(self, p: Path, text: str) -> None:
        if self.dry:
            self.out(f"  WOULD write {p} ({len(text)} bytes): {text.strip().splitlines()[0][:140] if text.strip() else ''}")
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(text)
        tmp.replace(p)

    def append(self, p: Path, text: str) -> None:
        if self.dry:
            self.out(f"  WOULD append to {p}: {text.strip()[:160]}")
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a") as f:
            f.write(text)

    def remove(self, p: Path) -> None:
        if self.dry:
            self.out(f"  WOULD remove {p}")
            return
        p.unlink(missing_ok=True)

    def copy_library(self, src: Path, dst: Path) -> None:
        if self.dry:
            self.out(f"  WOULD copy {src} -> {dst}")
            return
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))


# ------------------------------------------------------------------------------------------------ the driver
class Driver:
    def __init__(self, world: World, assume: str | None = None):
        self.w, self.assume = world, assume
        self.virtual_ended: dict[int, dict] = {}   # dry run: the ended.json it would have written
        self.log_lines: list[str] = []
        self.action = ""
        self.next = ""

    # ---- reporting
    def say(self, msg: str) -> None:
        self.log_lines.append(msg)
        self.w.out(msg)

    def did(self, action: str, nxt: str = "") -> None:
        self.action, self.next = action, nxt or self.next
        self.say(f"ACTION: {action}")

    def last_md(self, state: str, blocked: str | None = None) -> None:
        t = self.w.now()
        if self.w.dry:
            stalled, arch = archive_status()
            self.w.out((f"BLOCKED: {blocked}\n" if blocked else "") + (f"{stalled}\n" if stalled else "")
                       + f"STATE: {state}\nNEXT: {self.next or '—'}\n" + arch)
            return
        if blocked and not (DRIVER_DIR / "BLOCKED").exists():
            self.w.write(DRIVER_DIR / "BLOCKED", f"{iso(t)} {blocked}\n")
        prev = jload(DRIVER_DIR / "last.json", {}) or {}
        last_action, last_at = (self.action, iso(t)) if self.action else (prev.get("action", "—"), prev.get("at", "—"))
        lines = []
        stalled, arch = archive_status()
        if blocked:
            lines.append(f"BLOCKED: {blocked}")
        if stalled:                      # line 1 unless the driver is BLOCKED (then line 2)
            lines.append(stalled)
        for f in sorted(RUNS.glob("lineage-*/CONFORMANCE-FAILED")):   # stage/conformance.py: a hold after a failed repair
            first = (f.read_text(errors="replace").strip().splitlines() or [""])[0]
            lines.append(f"HELD: {f.parent.name} exam conformance failed after auto-repair ({first[:160]}); Hegemon fixes it")
        for f in sorted(RUNS.glob("lineage-*/CONFORMANCE-REVIEW")):   # repaired and running: off-spec history to review
            lines.append(f"REVIEW: {f.parent.name} exam conformance auto-repaired; history in {f}")
        pr = jload(DRIVER_DIR / "pool-refused.json")   # D83: ready tasks the last boundary's join refused
        if isinstance(pr, dict) and pr.get("tasks"):
            lines.append(f"POOL: the {pr.get('boundary')} join refused {', '.join(sorted(pr['tasks']))} (D83: no passing "
                         f"reference record; they stay in the pool) at {pr.get('at')}")
        for f in sorted(DRIVER_DIR.glob("touch-graft-lineage-*.json")):   # D99 note 4: an era-2 seed's touch graft
            tg = jload(f)
            if isinstance(tg, dict) and tg.get("status") != "verified":
                lines.append(f"TOUCH: {tg.get('line') or f}")
        for f in sorted(DRIVER_DIR.glob("repeat-cut-lineage-*.json")):   # D105: a champion repeat a driver stop cut
            rc = jload(f)
            if isinstance(rc, dict) and rc.get("at") and t - parse_iso(rc["at"]) < 24 * 3600:
                lines += [f"REPEAT: lineage {rc.get('lineage')}: {x}" for x in rc.get("lines") or []]
        lines += void_lines()   # D113 rule 11: a void generation (the pack's gens/gen-K/void.json); Hegemon reads it here
        lines += gpu_kind_lines()   # D122 addendum item 2 (gpu_kinds, lineage 11+): a GPU kind missing while cells wait
        if lines:
            lines.append("")
        lines += ["# Lineage driver (scripts/lineages.py, unit jane-lineages)", "",
                  f"- checked: {iso(t)}", f"- state: {state}", f"- last action: {last_action} ({last_at})",
                  f"- next: {self.next or '—'}", arch, "",
                  "Pause the loop: `systemctl --user stop jane-lineages`. Docs: docs/operations/lineages.md."]
        self.w.write(DRIVER_DIR / "LAST.md", "\n".join(lines) + "\n")
        if self.action:
            self.w.write(DRIVER_DIR / "last.json", json.dumps({"action": self.action, "at": iso(t)}) + "\n")
        prev_state = (DRIVER_DIR / "state.txt").read_text() if (DRIVER_DIR / "state.txt").exists() else ""
        if self.action or prev_state.strip() != state.strip():
            self.w.append(DRIVER_DIR / "driver.log", f"{iso(t)} {state}" + (f" | {self.action}" if self.action else "") + "\n")
            self.w.write(DRIVER_DIR / "state.txt", state + "\n")

    @staticmethod
    def block(_n: int | None, why: str) -> None:
        raise Blocked(why)

    def unblock(self, *paths: Path) -> None:
        for p in paths:
            if p.exists():
                self.w.remove(p)
                self.say(f"cleared {p}")

    # ---- driver.json
    def dj(self, n: int) -> dict:
        return jload(run_dir(n) / "driver.json", {}) or {}

    def save_dj(self, n: int, d: dict) -> None:
        self.w.write(run_dir(n) / "driver.json", json.dumps(d, indent=1) + "\n")

    def event(self, n: int, ev: dict) -> None:
        st = jload(run_dir(n) / "state.json", {}) or {}
        rec = {"ts": iso(self.w.now()), "lineage": f"lineage-{n}", "gen": st.get("gen", 0),
               "examDigest": st.get("examDigest") or rule_digest(self.rule_text(n)), **ev}
        self.w.append(run_dir(n) / "events.jsonl", json.dumps(rec) + "\n")

    def rule_text(self, n: int) -> str:
        try:
            return (run_dir(n) / "ADOPTION-RULE.md").read_text()
        except OSError:
            return ""

    # ---- one pass
    def tick(self) -> int:
        """One decision. Returns the seconds to sleep."""
        self.action, self.next = "", ""
        kind, n = active_lineage()   # D101: an old runs/BLOCKED-budget holds nothing
        try:
            if kind == "none":
                self.next = "freeze a lineage by hand (scripts/freeze.sh N)"
                self.last_md("no lineage with an ADOPTION-RULE.md")
                return POLL_S
            if kind == "boundary":
                state = self.boundary(n)
            else:
                state = self.watch(n)
                if self.w.dry and n in self.virtual_ended:   # a dry run shows the boundary in the same pass
                    state = self.boundary(n)
            self.unblock(DRIVER_DIR / "BLOCKED")
            self.last_md(state)
            return POLL_S
        except Wait as e:
            self.unblock(DRIVER_DIR / "BLOCKED")
            self.last_md(str(e))
            return POLL_S
        except Blocked as e:
            self.next = self.next or "retry hourly"
            self.last_md(f"lineage {n}: blocked", blocked=str(e))
            return POLL_S

    # ---- an open lineage
    def watch(self, n: int) -> str:
        run = run_dir(n)
        d = self.dj(n)
        unit = f"jane-lineage-{n}"
        helpers = [u for u in self.w.active_units(f"jane-lineage-{n}-*", f"jh-freeze-lineage-{n}.service")
                   if u != f"{unit}-final.service"]
        running = self.w.unit_active(unit)
        if running:
            self.capture(n, d, unit)
        if self.assume is None and running:
            if (run / "STOP").exists() and (run / "STOP").read_text(errors="replace").strip().startswith(RETIRED_BUDGET):
                self.retire_budget_stop(n, d, (run / "STOP").read_text(errors="replace").strip())   # D101: before the
            st = jload(run / "state.json", {}) or {}                                              # core reads it
            if (run / "BLOCKED").exists() and st.get("gen", 0) > int(d.get("blocked_gen", -1)):
                self.unblock(run / "BLOCKED")
            self.post_start(n, d)
            self.ft_progress(n, d, st)
            self.verdicts(n, d, st)
            self.task_diversity(n, d)
            self.libscan(n, d)
            self.components_ledger(n, d)
            self.capacity_refresh(n, d)
            self.keep_warm(n, d)
            fired = self.end_rule(n, d, unit) or self.pack_restart(n, d, unit)
            if fired:
                return fired
            stop = " (STOP armed: it stops at the next generation boundary)" if (run / "STOP").exists() else ""
            self.next = f"wait for {unit} to exit"
            # state.json `gen` counts FINISHED generations (verdicts): the one running is gen+1 (gen 0 before state.json)
            k = int(st.get("gen", 0)) if st else None
            gen_lbl = (f"gen {k + 1} ({k} verdict{'' if k == 1 else 's'} written)" if k is not None
                       else "gen 0 (the seed's arms; no state.json yet)")
            return f"lineage {n}: running, {gen_lbl}{stop}"
        if self.assume is None and self.w.unit_active(f"{unit}-final"):
            self.next = "wait for the final (final.json)"
            return f"lineage {n}: final running"
        if helpers and self.assume is None:
            self.next = f"wait for {', '.join(helpers)}"
            return f"lineage {n}: helper unit active ({', '.join(helpers)}); its owner restarts the lineage"
        if (run / "END-REQUEST").exists():
            return self.end(n, "operator: " + (run / "END-REQUEST").read_text().strip())
        if (run / "CONFORMANCE-FAILED").exists():   # stage/conformance.py: off-spec apparatus; never crash-restart into it
            first = ((run / "CONFORMANCE-FAILED").read_text(errors="replace").strip().splitlines() or [""])[0]
            self.next = (f"operator: fix the apparatus, record it in {run}/change-ledger.jsonl, delete "
                         f"{run}/CONFORMANCE-FAILED (the driver then restarts it)")
            return f"lineage {n}: HELD, exam conformance failed: {first[:200]}"
        if (run / "STOP").exists() and self.assume not in ("crash", "stop-lifted") and \
                not (self.assume or "").startswith("stopped:"):
            txt = (run / "STOP").read_text().strip()
            if txt.startswith(RETIRED_BUDGET):   # D101: the retired spend tracker's STOP has no owner: set it aside
                return self.retire_budget_stop(n, d, txt)
            changed = d.pop("stop_absent_since", None) is not None
            if not d.get("stop_seen"):
                d["stop_seen"] = iso(self.w.now())
                changed = True
            if changed:
                self.save_dj(n, d)
            self.next = "nothing: the STOP's owner restarts or ends it (the driver never deletes a STOP)"
            return f"lineage {n}: stopped by STOP ({txt[:160]}); waiting"
        if not started(n):
            return self.start(n)
        if d.get("stop_seen") and self.assume is None:   # a STOP we saw was lifted: its owner restarts first
            if not d.get("stop_absent_since"):
                d["stop_absent_since"] = iso(self.w.now())
                self.save_dj(n, d)
            if self.w.now() - parse_iso(d["stop_absent_since"]) < STOP_LIFTED_GRACE_S:
                raise Wait(f"lineage {n}: STOP lifted at {d['stop_absent_since']}; {STOP_LIFTED_GRACE_S // 60} min "
                           "grace for its owner to restart it")
        if self.assume is None and (run / "lineage.log").exists() and \
                self.w.now() - (run / "lineage.log").stat().st_mtime < SETTLE_S:
            raise Wait(f"lineage {n}: unit exited < {SETTLE_S} s ago; settling")
        data = (run / "lineage.log").read_bytes() if (run / "lineage.log").exists() else b""
        off = min(int((d.get("invocation") or {}).get("log_offset", 0)), len(data))   # bytes -> characters
        kind, why = classify_log(data.decode(errors="replace"), len(data[:off].decode(errors="replace")))
        ps = d.get("pack_stop")   # restart_for_pack stopped this invocation (SIGTERM, no stop line): no crash
        if kind == "crash" and self.assume is None and isinstance(ps, dict) and \
                ps.get("invocation") == (d.get("invocation") or {}).get("id"):
            kind, why = "pack", (f"the driver's planned pack restart (unit stopped at {ps.get('at')} so generation "
                                  f"{ps.get('gen')} drafts with the live pack)")
        if self.assume == "crash":
            kind, why = "crash", "(assumed) exited without a stop line"
        elif self.assume == "stop-lifted":
            kind, why = "stop", "STOP file: (assumed) lifted"
        elif self.assume and self.assume.startswith("stopped:"):
            kind, why = "stop", self.assume.split(":", 1)[1].strip()
        st = jload(run / "state.json", {}) or {}
        mismatch = state_record_mismatch(run, st)
        if mismatch:
            if not (run / "BLOCKED").exists():
                self.w.write(run / "BLOCKED", f"{iso(self.w.now())} lineage {n}: {mismatch}\n")
            raise Blocked(f"lineage {n}: {mismatch}")
        target = rule_generations(self.rule_text(n))
        if kind == "stop" and why.startswith("ran ") and int(st.get("gen", 0)) < target:
            return self.restart(n, d, "resume", f"{why}, but gen {st.get('gen', 0)} < {target} pre-registered")
        if kind == "stop" and why.startswith(f"STOP file: {RETIRED_BUDGET}"):   # D101: a retired budget STOP (set
            return self.restart(n, d, "resume", f"{why[:200]} (D101: no budget; its STOP was set aside)")   # aside)
        if kind == "stop" and why.startswith(RETIRED_BUDGET):   # D101: the core's own --max-usd stop is no end:
            d.setdefault("args", {})["max_usd"] = None          # resume without --max-usd
            d["no_max_usd"] = iso(self.w.now())
            self.save_dj(n, d)
            return self.restart(n, d, "resume", f"{why[:200]} (D101: no budget; resumed without --max-usd)")
        if kind == "stop" and is_real_end(why):
            return self.end(n, why)
        if kind == "stop" and why.startswith("STOP file"):
            if not d.get("stop_absent_since"):
                d["stop_absent_since"] = iso(self.w.now())
                self.save_dj(n, d)
            since = parse_iso(d["stop_absent_since"])
            if self.w.now() - since < STOP_LIFTED_GRACE_S and self.assume is None:
                raise Wait(f"lineage {n}: STOP lifted at {d['stop_absent_since']}; {STOP_LIFTED_GRACE_S // 60} min "
                           "grace for its owner to restart it")
            if st and int(st.get("gen", 0)) >= target:
                return self.end(n, f"ran {target} generation(s) (STOP lifted after target reached)")
            return self.restart(n, d, "resume", "its STOP was lifted and nobody restarted it")
        if kind in ("crash", "pack") and self.assume is None:   # an end rule due at this verdict ends it before any
            fired = self.end_rule(n, d, unit)                      # restart (a Blocked restart must not swallow it)
            if fired:
                return fired
        if kind in ("crash", "pack") and int(st.get("gen", 0)) >= target and st:
            return self.end(n, f"ran {target} generation(s) (crashed after the last one: {why})")
        return self.restart(n, d, "pack" if kind == "pack" else "crash", why)

    def capture(self, n: int, d: dict, unit: str) -> None:
        """Record the running unit's arguments, checkout and log offset (once per invocation)."""
        info = self.w.unit_show(unit)
        inv = info.get("InvocationID", "")
        if not inv or (d.get("invocation") or {}).get("id") == inv:
            return
        log = run_dir(n) / "lineage.log"
        args = parse_execstart(info.get("ExecStart", ""))
        d["invocation"] = {"id": inv, "seen": iso(self.w.now()), "started": info.get("ExecMainStartTimestamp", ""),
                           "log_offset": log.stat().st_size if log.exists() else 0, "args": args}
        d["args"] = {**DEFAULTS, **(d.get("args") or {}), **{k: v for k, v in args.items() if k != "generations"}}
        d["checkout"] = info.get("WorkingDirectory") or d.get("checkout") or str(LIVE)
        src = re.search(r"(?:^|\s)JH_SRC_REF=([0-9a-f]{7,40})(?:\s|$)", info.get("Environment", ""))
        if src:   # the box bundle's pin: a restart reuses it, never the live checkout's HEAD (it may have moved)
            d["src_ref"] = src.group(1)
        d.setdefault("first_seen", iso(self.w.now()))
        d.pop("pack_stop", None)
        d.pop("stop_seen", None)
        d.pop("stop_absent_since", None)
        self.save_dj(n, d)
        self.say(f"lineage {n}: new invocation {inv[:12]} ({args})")

    # ---- restarts
    def night_env(self, n: int) -> dict:
        """Remote nights (docs/operations/remote-nights.md): driver/night-remote-lineage-<n>.json {"enabled": true, ...}
        makes every start and restart of lineage n pass JH_NIGHT_REMOTE=1 (nights on a jh-night box, the devbox cap off);
        absent or disabled: nights on the devbox (2 at once). Read at each start, so a crash restart keeps the choice."""
        req = jload(DRIVER_DIR / f"night-remote-lineage-{n}.json")
        if not (isinstance(req, dict) and req.get("enabled")):
            return {}
        g = req.get("from_gen")   # only from a generation boundary: gen from_gen-1 must be finished (a crash
        if isinstance(g, int) and g >= 1:   # restart mid-generation keeps the nights where that generation started them)
            run = run_dir(n)       # generation 0 writes no record.json: its end is state.json (as pack_restart reads it)
            done = (run / "state.json") if g == 1 else (run / "gens" / f"gen-{g - 1}" / "record.json")
            if not done.exists():
                return {}
        cap = run_dir(n) / "capacity.json"   # the devbox cap's nights_max (2) gives way to the plan's again
        c = jload(cap)
        if isinstance(c, dict) and c.get("nights_max_plan") and c.get("nights_max") != c["nights_max_plan"]:
            c["nights_max"], c["nights_max_why"] = c["nights_max_plan"], "remote nights: the plan's nights_max"
            self.w.write(cap, json.dumps(c, indent=1) + "\n")
        return {"JH_NIGHT_REMOTE": "1", "JH_NIGHT_CAMPAIGN": str(req.get("campaign") or "jh-night")}

    def restart(self, n: int, d: dict, kind: str, why: str) -> str:
        run = run_dir(n)
        t = self.w.now()
        restarts = d.get("restarts") or []
        recent = [r for r in restarts if r.get("kind") == "crash" and t - r.get("t", 0) < CRASH_WINDOW_S]
        last_t = max([r.get("t", 0) for r in restarts] or [0])
        if kind == "crash":
            if len(recent) >= CRASH_LIMIT:
                tail = "\n".join(((run / "lineage.log").read_text(errors="replace").splitlines() or [""])[-40:]) \
                    if (run / "lineage.log").exists() else ""
                if not (run / "BLOCKED").exists():
                    st = jload(run / "state.json", {}) or {}
                    d["blocked_gen"] = st.get("gen", 0)
                    self.save_dj(n, d)
                    self.w.write(run / "BLOCKED", f"{iso(t)} lineage {n}: {len(recent)} crashes in 2 h; last: {why}\n"
                                                  f"retrying hourly. lineage.log tail:\n{tail}\n")
                if t - last_t < BLOCKED_RETRY_S:
                    self.next = f"hourly retry at {iso(last_t + BLOCKED_RETRY_S)}"
                    raise Blocked(f"lineage {n} crashed {len(recent)} times in 2 h (last: {why[:200]}); "
                                  f"RUN/BLOCKED written; retrying hourly")
            else:
                backoff = 0 if not recent else min(1800, 60 * 2 ** (len(recent) - 1))
                if t - last_t < backoff:
                    raise Wait(f"lineage {n}: crashed ({why[:160]}); restart backoff until {iso(last_t + backoff)}")
        st = jload(run / "state.json", {}) or {}
        mismatch = state_record_mismatch(run, st)
        if mismatch:
            if not (run / "BLOCKED").exists():
                self.w.write(run / "BLOCKED", f"{iso(t)} lineage {n}: {mismatch}\n")
            raise Blocked(f"lineage {n}: {mismatch}")
        target = rule_generations(self.rule_text(n))
        exam_obj = load_lineage_exam(n)
        horizon = terminal_horizon(n, self.rule_text(n), exam_obj)
        if horizon is not None:
            fix_gens, fix_cands = horizon
            if target != fix_gens:
                raise Blocked(f"lineage {n} terminal horizon mismatch: ADOPTION-RULE parses {target} gen(s), "
                              f"expected fixed {fix_gens}")
            target = fix_gens
        remaining = target - int(st.get("gen", 0))
        if st and remaining <= 0:
            return self.end(n, f"ran {target} generation(s) (target already reached at gen {st.get('gen')}; no extra generation)")
        args = {**DEFAULTS, **(d.get("args") or {})}
        if horizon is not None:
            fix_gens, fix_cands = horizon
            planned = d.get("planned")
            if isinstance(planned, dict):
                if planned.get("generations") is not None and int(planned["generations"]) != fix_gens:
                    raise Blocked(f"lineage {n} stale/conflicting driver.json planned.generations="
                                  f"{planned['generations']} != fixed {fix_gens}; refusing restart")
                if planned.get("candidates") is not None and int(planned["candidates"]) != fix_cands:
                    raise Blocked(f"lineage {n} stale/conflicting driver.json planned.candidates="
                                  f"{planned['candidates']} != fixed {fix_cands}; refusing restart")
            saved_args = d.get("args")
            if isinstance(saved_args, dict) and saved_args.get("candidates") is not None and \
                    int(saved_args["candidates"]) != fix_cands:
                raise Blocked(f"lineage {n} stale/conflicting driver.json args.candidates="
                              f"{saved_args['candidates']} != fixed {fix_cands}; refusing restart")
            args["candidates"] = fix_cands
        slot_err = draft_slots_problem(n, int(args["candidates"]), exam_obj, gen=int(st.get("gen", 0)) + 1)
        if slot_err:
            raise Blocked(slot_err)
        if "max_usd" not in args and not d.get("no_max_usd"):   # never seen running by the driver: an operator's
            usd = ledger_max_usd(run)                               # recorded change, else the rule's; else none (D101)
            lit = re.search(r"--max-usd (\d+(?:\.\d+)?)", self.rule_text(n))
            args["max_usd"] = usd if usd is not None else (float(lit.group(1)) if lit else None)
        gens = remaining if st else target
        # the core resumes only from the checkout the lineage froze in, with its exam digest: else BLOCKED, never a
        # restart from another directory
        if d.get("checkout") and Path(d["checkout"]).resolve() != LIVE.resolve():
            raise Blocked(f"lineage {n} runs from {d['checkout']}, not the live checkout {LIVE}: not restarting")
        want, live = st.get("examDigest"), self.w.core_digest(n)
        if want and live != want:
            raise Blocked(f"lineage {n} froze exam {want} but {LIVE} gives {live}: not restarting")
        # D101: a lineage that ran with --max-usd keeps its recorded value on a restart (lineage 8); none -> no flag
        usd = [] if args.get("max_usd") is None else ["--max-usd", f"{float(args['max_usd']):g}"]
        argv = ["start", str(n), "--generations", str(gens), "--candidates", str(args["candidates"]),
                *usd, "--bar", f"{args['bar']:g}"]
        self.require_quiet(f"restart lineage {n}")
        self.w.append(run / "lineage.log", f"{iso(t)} lineages: {'restart' if kind == 'crash' else 'resume'} lineage {n} "
                                           f"({kind}: {why[:300]}) -> lineage.sh {' '.join(argv)}\n")
        self.w.sh(["systemctl", "--user", "reset-failed", f"jane-lineage-{n}"], 30)
        r = self.w.lineage_sh(argv, env={**({"JH_SRC_REF": d["src_ref"]} if d.get("src_ref") else {}),
                                         **self.night_env(n)} or None)
        restarts.append({"t": t, "at": iso(t), "kind": kind, "why": why[:500], "argv": argv, "rc": r.returncode})
        d["restarts"] = restarts[-50:]
        d["invocation"] = {"id": "", "log_offset": 0}
        d.pop("pack_stop", None)
        d.pop("stop_seen", None)
        d.pop("stop_absent_since", None)
        self.save_dj(n, d)
        self.event(n, {"event": "note", "side": "system", "actor": "lineages",
                       "summary": f"lineage {n} {'restarted after a crash' if kind == 'crash' else 'resumed'} "
                                  f"({why[:200]}): lineage.sh {' '.join(argv)}"})
        self.did(f"lineage {n}: {'restarted' if kind == 'crash' else 'resumed'} ({why[:120]}) with "
                 f"lineage.sh {' '.join(argv)} (rc {r.returncode})", f"watch jane-lineage-{n}")
        return f"lineage {n}: {kind} restart issued"

    def require_quiet(self, what: str) -> None:
        busy = [u for u in self.w.active_units("jane-lineage-*", "jh-freeze-lineage-*")]
        if busy and self.assume is None:
            raise Wait(f"{what}: waiting for {', '.join(busy)}")

    # ---- the end of a lineage
    def end_rule(self, n: int, d: dict, unit: str) -> str | None:
        """D80 (overseer, Nov 19): a pre-registered end rule, driver/end-rule-lineage-<n>.json {gen, soft_gates,
        seeds: [{library, library_sha, lowerO, label}], harness_patch, note}. At generation `gen`'s verdict
        (gens/gen-<gen>/record.json): a promotion -> nothing (the lineage continues); else any candidate of that
        generation with a significant objective gain (lowerO > 0) whose only failed gates are soft -> write lineage
        n+1's seed override (the library with the highest lowerO among the rule's seeds and those candidates' measured
        libraries), END-REQUEST, stop the unit (a next-generation draft in flight is voided, nothing scored); the next
        tick ends lineage n and the boundary starts lineage n+1. Else nothing. Fires once."""
        rp = DRIVER_DIR / f"end-rule-lineage-{n}.json"
        rule = jload(rp)
        if not rule and not d.get("end_rule"):   # D99: an era-2 step exam carries its own end rule (era2_step)
            try:
                rule = _e2mod().step_rule(jload(LIVE / f"pack/exams/lineage-{n}.json"))
            except Exception as e:  # noqa: BLE001 - a malformed key is said, never fatal
                self.say(f"lineage {n}: era2_step unreadable ({type(e).__name__}: {e}); no step end rule")
                rule = None
        if not rule or d.get("end_rule"):
            return None
        run = RUNS / f"lineage-{n}"
        g = int(rule["gen"])
        rec = jload(run / "gens" / f"gen-{g}" / "record.json")
        exam_obj = load_lineage_exam(n)
        is_terminal = bool(project_terminal_reason(n, exam_obj)) or terminal_final_always(n, exam_obj)
        # D113 rule 3 (non-terminal lineages only): a void generation is no verdict and never ends a lineage.
        # On a terminal lineage (R2-AS2 + R2-AS2-A1-void), gen g is the single fixed generation (even if void,
        # gen g+1 is NEVER drafted; end() handles quarantine/disposition after state.json reaches gen >= g).
        if not is_terminal:
            while rec and gen_void(run, g):
                if not (d.get("end_rule_void") or {}).get(str(g)):
                    d.setdefault("end_rule_void", {})[str(g)] = iso(self.w.now())
                    self.save_dj(n, d)
                    self.did(f"end rule: lineage {n} gen {g} is void (D113 rule 3: {gen_void(run, g)[:200]}); the rule "
                             f"applies at gen {g + 1}'s verdict instead")
                g += 1
                rec = jload(run / "gens" / f"gen-{g}" / "record.json")
        if not rec:
            return None
        if is_terminal:
            # Fable B (rev 3): on a terminal lineage, NEVER fire end_rule before state.json exists and has reached
            # gen >= g (prevents stopping the unit between record.json and state.json writes and tripping our own
            # orphan-record crash guard for ALL branches: retained, promoted, and void!).
            st = jload(run / "state.json")
            if not isinstance(st, dict) or int(st.get("gen", 0)) < g:
                return None
            if rec.get("winner") and (st.get("champion") or {}).get("id") != rec["winner"]:
                return None
            return self.end_rule_retained(n, g, d, unit, rule)
        if rule.get("mode") == "era2-step":   # D99: the step ends at gen g's verdict, promoted (final) or not
            return self.end_rule_retained(n, g, d, unit, rule)
        if rec.get("winner"):
            d["end_rule"] = {"at": iso(self.w.now()), "result": f"gen {g} promoted {rec['winner']}: lineage {n} continues"}
            self.save_dj(n, d)
            self.did(f"D80 end rule: gen {g} promoted {rec['winner']}; lineage {n} continues")
            return self.restart_for_pack(n, g, d, unit, rule)
        if rule.get("mode") == "retained":   # D84: no promotion at gen g ends the lineage
            return self.end_rule_retained(n, g, d, unit, rule)
        led = jload(run / "components.json", {}) or {}
        soft = set(rule.get("soft_gates") or [])
        hits = []
        for c in led.get("candidates") or []:
            e = c.get("effect") or {}
            if int(c.get("lineage", -1)) != n or int(c.get("gen", -1)) != g or e.get("status") != "measured":
                continue
            gates = e.get("gates") or []
            if (e.get("lowerO") or 0) > 0 and gates and set(gates) <= soft and not e.get("promoted"):
                hits.append(c)
        if not hits:
            d["end_rule"] = {"at": iso(self.w.now()), "result": f"gen {g}: no significant candidate blocked only by "
                             f"{sorted(soft)}: lineage {n} continues"}
            self.save_dj(n, d)
            self.did(f"D80 end rule: gen {g} did not meet it; lineage {n} continues")
            return self.restart_for_pack(n, g, d, unit, rule)
        opts = [dict(x) for x in rule.get("seeds") or []]
        for c in hits:
            rj = jload(run / "rounds" / c["id"] / "round.json", {}) or {}
            nights = rj.get("nights") or []
            outs = rj.get("library_outs") or []
            lib = next((outs[i] for i, nt in enumerate(nights) if (nt or {}).get("shipped") and i < len(outs)), None) \
                or rj.get("library_in")
            if lib and Path(lib).is_dir():
                opts.append({"library": str(lib), "library_sha": files_sha_full(Path(lib))[:16],
                             "lowerO": float(c["effect"]["lowerO"]), "label": f"{c['id']} \"{c.get('label')}\"'s library"})
        best = sorted(opts, key=lambda x: -float(x.get("lowerO") or 0))[0]   # ties: the rule's own seed (listed first)
        why = (f"D80 end rule (pre-registered {rule.get('note', '')}): lineage {n} gen {g}: "
               + "; ".join(f"{c['id']} lowerO {c['effect']['lowerO']:+.3f} blocked only by {c['effect'].get('gates')}"
                           for c in hits) + f" -> lineage {n + 1} seeded with {best['label']} (lowerO {best['lowerO']:+.3f})")
        ov = {"library": best["library"], "library_sha": best["library_sha"], "requires_exam_key": RUST_KEY,
              "label": f"{best['label']} (D80)", "desc": why[:900], "by": "hegemon (D80 end rule)"}
        if rule.get("harness_patch"):
            ov["harness_patch"] = rule["harness_patch"]
        self.w.write(override_path(n + 1), json.dumps(ov, indent=1) + "\n")
        self.w.write(run / "END-REQUEST", why + "\n")
        d["end_rule"] = {"at": iso(self.w.now()), "result": "fired", "why": why, "seed": best}
        self.save_dj(n, d)
        self.repeat_cut(n, g, at_end=True)
        r = self.w.sh(["systemctl", "--user", "stop", unit], 240)
        self.event(n, {"event": "lineage-end-rule", "gen": g, "fired": True, "summary": why[:500]})
        self.did(f"D80 end rule fired: {why[:300]} (unit stop rc {r.returncode})",
                 f"lineage {n} ends at the next tick; lineage {n + 1} starts from the override")
        return f"lineage {n}: D80 end rule fired at gen {g}; ending"

    def end_rule_retained(self, n: int, g: int, d: dict, unit: str, rule: dict) -> str | None:
        """D84 (overseer, Nov 20; written before lineage 5 gen 2 was scored): an end rule with `"mode": "retained"`.
        Generation g retained the champion (record.json has no winner; a promotion was handled before this), so lineage
        n ends at this verdict and lineage n+1 starts at once on lineage n's CHAMPION: its harness (state.json
        champion files, written to driver/champion-harness-lineage-<n>/) and the library of its round's first night
        that shipped a new library (seed()'s adopted-path rule), else the library its round started from. Written as
        lineage n+1's seed override, then END-REQUEST and the unit stop, exactly as D80. Fires once. When the champion
        has no library on disk the rule does not fire (recorded; the lineage continues)."""
        run = RUNS / f"lineage-{n}"
        st = jload(run / "state.json", {}) or {}
        exam_obj = load_lineage_exam(n)
        is_terminal = bool(project_terminal_reason(n, exam_obj)) or terminal_final_always(n, exam_obj)
        era2 = rule.get("mode") == "era2-step"
        tagd = "D99 era-2 step" if era2 else "D84"
        rec = jload(run / "gens" / f"gen-{g}" / "record.json", {}) or {}
        if is_terminal:
            # Fable A + B (rev 3): on a terminal lineage (last_lineage / PROJECT-TERMINAL / terminal_final_always),
            # wait until state.json has reached gen >= g (all branches: retained, promoted, void), write NOTHING for
            # lineage n+1 (NO seed-override-lineage-(n+1).json, NO champion-harness-lineage-n/), and emit NO text
            # naming lineage n+1 in the ledger, END-REQUEST, or driver.json.
            if not st or int(st.get("gen", 0)) < g:
                return None
            champ_t = st.get("champion") or {}
            if rec.get("winner") and champ_t.get("id") != rec["winner"]:
                return None
            if rec.get("void"):
                why = (f"terminal lineage {n} gen {g} complete (void); final starts only with a confirmed "
                       f"disposition receipt, else quarantined, no next lineage")
                next_action = (f"lineage {n} final starts only with a confirmed disposition receipt, "
                               f"else quarantined; no next lineage")
            else:
                outcome = f"promoted {rec['winner']}" if rec.get("winner") else "retained champion"
                why = f"terminal lineage {n} gen {g} complete ({outcome}); proceeding to final, no next lineage"
                next_action = f"lineage {n} proceeds to its single terminal final at the next tick; no next lineage"
            self.w.write(run / "END-REQUEST", why + "\n")
            d["end_rule"] = {"at": iso(self.w.now()), "result": "fired", "why": why, "terminal": True}
            self.save_dj(n, d)
            self.repeat_cut(n, g, at_end=True)
            r = self.w.sh(["systemctl", "--user", "stop", unit], 240)
            self.w.append(run / "change-ledger.jsonl", json.dumps({
                "schemaVersion": 1, "ts": iso(self.w.now()), "side": "teacher", "actor": "lineages", "kind": "note",
                "subject": f"lineage {n} end rule (terminal)", "generation": g, "summary": why[:600]}) + "\n")
            self.event(n, {"event": "lineage-end-rule", "gen": g, "fired": True, "terminal": True, "summary": why[:500]})
            self.did(f"terminal end rule fired: {why[:300]} (unit stop rc {r.returncode})", next_action)
            return f"lineage {n}: terminal end rule fired at gen {g}; ending"
        champ = st.get("champion") or {}
        rnd = jload(run / "rounds" / str(champ.get("id", "?")) / "round.json", {}) or {}
        lib_in = Path(rnd.get("library_in") or "/nonexistent")
        in_sha = files_sha(lib_in) if lib_in.is_dir() else None
        pick, k = (lib_in if lib_in.is_dir() else None), None
        for i, q in enumerate(rnd.get("library_outs") or [rnd.get("library_out")]):
            if q and Path(q).is_dir() and files_sha(Path(q)) != in_sha:
                pick, k = Path(q), i
                break
        files = {f: t for f, t in (champ.get("files") or {}).items() if f in HARNESS_FILES and isinstance(t, str)}
        if era2:
            if rec.get("winner") and champ.get("id") != rec["winner"]:   # the state lags the verdict: not yet
                return None
        if pick is None or not files:
            d["end_rule"] = {"at": iso(self.w.now()), "result": f"{tagd} not fired: champion {champ.get('id')} has "
                             f"{'no library on disk' if pick is None else 'no harness files'}; lineage {n} continues"}
            self.save_dj(n, d)
            self.did(d["end_rule"]["result"])
            return None
        hdir = DRIVER_DIR / f"champion-harness-lineage-{n}"
        patch = {}
        for rel, text in sorted(files.items()):
            self.w.write(hdir / rel, text)
            patch[rel] = str(hdir / rel)
        sha = files_sha_full(pick)[:16]
        night = f"night-{k} library" if k is not None else "round's input library (no night shipped)"
        label = f"lineage {n} champion {champ.get('id')} \"{champ.get('label', '')}\" + its {night} `{sha}` ({'D99' if era2 else 'D84'})"
        if era2:   # D99 seed carry: the step's champion + its first shipped night library, adopted or not
            promoted = bool((jload(run / "gens" / f"gen-{g}" / "record.json", {}) or {}).get("winner"))
            why = (f"D99 era-2 step end rule ({rule.get('note', '')}): lineage {n} gen {g} "
                   f"{'promoted' if promoted else 'retained'} the champion -> lineage {n} ends at this verdict"
                   f"{' (the final runs: it promoted)' if promoted else ''}; lineage {n + 1} seeds from {label}, "
                   "adopted or not")
        else:
            why = (f"D84 end rule (pre-registered {rule.get('note', '')}): lineage {n} gen {g} retained the champion -> "
                   f"lineage {n} ends at this verdict; lineage {n + 1} starts at once on {label}")
        ov = {"library": str(pick), "library_sha": sha,
              "requires_exam_key": RUST_KEY if is_rust_library(pick) else ("era" if era2 else "digest_paths"),
              "label": label, "desc": why[:900], "by": f"hegemon ({tagd} end rule)", "harness_patch": patch}
        self.w.write(override_path(n + 1), json.dumps(ov, indent=1) + "\n")
        self.w.write(run / "END-REQUEST", why + "\n")
        d["end_rule"] = {"at": iso(self.w.now()), "result": "fired", "why": why,
                         "seed": {"library": str(pick), "library_sha": sha, "night": k, "champion": champ.get("id")}}
        self.save_dj(n, d)
        self.repeat_cut(n, g, at_end=True)
        r = self.w.sh(["systemctl", "--user", "stop", unit], 240)
        self.w.append(run / "change-ledger.jsonl", json.dumps({
            "schemaVersion": 1, "ts": iso(self.w.now()), "side": "teacher", "actor": "lineages", "kind": "note",
            "subject": f"lineage {n} end rule ({tagd})", "generation": g, "summary": why[:600]}) + "\n")
        self.event(n, {"event": "lineage-end-rule", "gen": g, "fired": True, "summary": why[:500]})
        self.did(f"{tagd} end rule fired: {why[:300]} (unit stop rc {r.returncode})",
                 f"lineage {n} ends at the next tick; lineage {n + 1} starts from the override")
        return f"lineage {n}: {tagd} end rule fired at gen {g}; ending"

    def pack_restart(self, n: int, d: dict, unit: str) -> str | None:
        """A one-shot operator request, driver/pack-restart-lineage-<n>.json {gen, why} (Nov 20: D62 declared
        combinations): at generation `gen`'s verdict (gens/gen-<gen>/record.json), restart lineage n once so generation
        gen+1 drafts with the live checkout's pack and core (the lineage loaded both at its start), exactly as the end
        rule's restart_on_continue does: only while gen+1 has no round, its draft so far moves aside unscored. Never
        fatal; never repeated (driver.json `pack_restart`).
        `{"gen": 0}`: generation 0 writes no record.json; its end is state.json (the core writes it once, after the
        seed's dev and guard arms are complete, and drafts generation 1 at once in the same process, ~5 min to its
        first round). So the restart fires at the first tick that sees state.json while no g1-* round exists: the unit
        stops mid-draft, gens/gen-1 (dossier, drafts; nothing scored) moves aside and the core resumes from state.json
        (generation 0 is never re-run) and drafts generation 1 with the live pack."""
        rp = DRIVER_DIR / f"pack-restart-lineage-{n}.json"
        req = jload(rp)
        if not req or d.get("pack_restart"):
            return None
        try:
            g = int(req["gen"])
        except (KeyError, TypeError, ValueError):
            return None
        run = RUNS / f"lineage-{n}"
        done = (run / "state.json") if g == 0 else (run / "gens" / f"gen-{g}" / "record.json")
        if not done.exists():
            return None
        d["pack_restart"] = {"at": iso(self.w.now()), "gen": g, "why": str(req.get("why") or "")[:300]}
        self.save_dj(n, d)
        return self.restart_for_pack(n, g, d, unit, {"restart_on_continue": True}, key="pack_restart")

    def restart_for_pack(self, n: int, g: int, d: dict, unit: str, rule: dict, key: str = "end_rule") -> str | None:
        """The end rule's `restart_on_continue` (Nov 19): when the lineage continues past generation g, restart its unit
        once so generation g+1 drafts with the live checkout's current pack code (the lineage loaded it at its start).
        Only while g+1 has not started a round: its draft so far (dossier, drafted candidates) moves aside unscored, and
        the next tick restarts the lineage as after a crash (the core resumes from its state). Never fatal."""
        if not rule.get("restart_on_continue"):
            return None
        run = RUNS / f"lineage-{n}"
        nxt = run / "gens" / f"gen-{g + 1}"
        if list((run / "rounds").glob(f"g{g + 1}-*")) if (run / "rounds").is_dir() else []:
            d[key]["restart"] = "skipped: generation rounds already started"
            self.save_dj(n, d)
            self.did(f"end rule restart skipped: gen {g + 1} rounds already started (it keeps the pack it has)")
            return None
        self.repeat_cut(n, g, at_end=False)
        d["pack_stop"] = {"at": iso(self.w.now()), "gen": g + 1, "invocation": (d.get("invocation") or {}).get("id")}
        self.save_dj(n, d)   # before the stop: the next tick restarts it as a pack restart, never as a crash
        r = self.w.sh(["systemctl", "--user", "stop", unit], 240)
        moved = ""
        if nxt.exists():
            dst = nxt.with_name(f"{nxt.name}.void-pack-{time.strftime('%H%MZ', time.gmtime(self.w.now()))}")
            if self.w.dry:
                self.say(f"  WOULD move {nxt} -> {dst.name}")
            else:
                nxt.rename(dst)
            moved = f"; {nxt.name} (draft only, nothing scored) moved to {dst.name}"
        why = (f"restart for the live pack at generation {g + 1} (end rule restart_on_continue: new dossier code "
               f"since the lineage started){moved}")
        self.w.append(run / "change-ledger.jsonl", json.dumps({
            "schemaVersion": 1, "ts": iso(self.w.now()), "side": "teacher", "actor": "lineages", "kind": "operator-rerun",
            "subject": f"gen-{g + 1} draft", "generation": g + 1, "summary": why}) + "\n")
        d[key]["restart"] = iso(self.w.now())
        self.save_dj(n, d)
        self.event(n, {"event": "note", "side": "system", "actor": "lineages", "summary": why})
        self.did(f"{why} (unit stop rc {r.returncode})", f"the next tick restarts lineage {n}")
        return f"lineage {n}: restarted for the live pack at gen {g + 1}"

    def repeat_cut(self, n: int, g: int, at_end: bool) -> None:
        """D105 (overseer, Nov 24): a driver stop of lineage n's unit never kills a champion repeat silently. Called just
        BEFORE the stop: every champion repeat (pack.ts championRepeat, tag g<K>-champ-repeat[-guard], K >= g) that has
        started (rounds/<champion>/<tag>.scenarios.json) and has no evals/<tag>.json gets one record, N of M cells done
        per arm (shifts/<tag>-<arm>/_lanes/state.json): a lineage.log line, a `note` event, driver/repeat-cut-lineage-
        <n>.json (a REPEAT line on LAST.md for 24 h) and LAST.md at once. The partial rows stay on disk untouched; the
        stop is never delayed for it (the verdict does not wait). Only for a lineage with the operator's switch
        driver/champion-repeat-lineage-<n>.json or the exam key champion_repeat. Never fatal."""
        try:
            run = RUNS / f"lineage-{n}"
            exam = jload(LIVE / "pack" / "exams" / f"lineage-{n}.json")
            if not jload(DRIVER_DIR / f"champion-repeat-lineage-{n}.json") and \
                    not (isinstance(exam, dict) and exam.get("champion_repeat")):
                return
            msgs = []
            for sc in sorted(run.glob("rounds/*/g*-champ-repeat*.scenarios.json")):
                tag = sc.name[:-len(".scenarios.json")]
                m = re.fullmatch(r"g(\d+)-champ-repeat(?:-guard)?", tag)
                if not m or int(m.group(1)) < g or (run / "evals" / f"{tag}.json").exists():
                    continue
                arms = []
                for a in sorted((sc.parent / "shifts").glob(f"{tag}-*")):
                    arm = a.name[len(tag) + 1:]
                    if arm.startswith("guard"):   # g<K>-champ-repeat-guard-* is the guard tag's own
                        continue
                    cells = (jload(a / "_lanes" / "state.json", {}) or {}).get("cells") or {}
                    done = sum(1 for c in cells.values() if isinstance(c, dict) and c.get("status") == "done")
                    arms.append(f"{arm} {done}/{len(cells)}")
                how = ("cut at the end of the lineage" if at_end else
                       "interrupted by the driver's pack restart (the restarted unit runs only its missing cells)")
                msgs.append(f"champion repeat of generation {m.group(1)} {how}: N of M cells done per arm: "
                            f"{', '.join(arms) or 'no arm started'}; the partial rows stay on disk untouched in "
                            f"{sc.parent}/shifts/{tag}-*/_lanes/state.json (evals/{tag}.json not written)")
            if not msgs:
                return
            t = iso(self.w.now())
            for msg in msgs:
                self.w.append(run / "lineage.log", f"{t} lineages: lineage {n}: {msg}\n")
                self.event(n, {"event": "note", "side": "system", "actor": "lineages", "summary": msg[:600]})
            self.w.write(DRIVER_DIR / f"repeat-cut-lineage-{n}.json",
                         json.dumps({"at": t, "lineage": n, "lines": msgs}, indent=1) + "\n")
            self.did(f"lineage {n}: {msgs[0][:300]}")
            self.last_md(f"lineage {n}: stopping the unit; {msgs[0]}")
        except Exception as e:  # noqa: BLE001 - measurement only: said, never blocks the stop
            self.say(f"lineage {n}: champion repeat record failed ({type(e).__name__}: {e})")

    def ensure_project_terminal_marker(self, n: int, exam: dict | None = None, *, source: str = "lineages") -> None:
        """R2-AS2 §3 (Fable #3): idempotently persist DRIVER_DIR/PROJECT-TERMINAL from the frozen exam's
        last_lineage=true so that even if pack/exams/lineage-N.json is later removed or edited on main,
        boundary(N), start_steps(N+1), and keep_warm(N+1) stay permanently blocked."""
        ex = exam if isinstance(exam, dict) else load_lineage_exam(n)
        if ex.get("last_lineage") is not True:
            return
        p = DRIVER_DIR / "PROJECT-TERMINAL"
        existing = jload(p)
        if isinstance(existing, dict) and isinstance(existing.get("last_lineage"), int) and existing["last_lineage"] <= n:
            return
        payload = {
            "last_lineage": n,
            "reason": f"frozen pack/exams/lineage-{n}.json sets last_lineage=true",
            "written_at": iso(self.w.now()),
            "written_by": f"scripts/lineages.py:{source}",
        }
        self.w.write(p, json.dumps(payload, indent=1) + "\n")

    def end(self, n: int, reason: str) -> str:
        run = run_dir(n)
        st = jload(run / "state.json", {}) or {}
        mismatch = state_record_mismatch(run, st)
        if mismatch:
            if not (run / "BLOCKED").exists():
                self.w.write(run / "BLOCKED", f"{iso(self.w.now())} lineage {n}: {mismatch}\n")
            raise Blocked(f"lineage {n}: {mismatch}")
        promos = st.get("promotions") or []
        d = self.dj(n)
        final = jload(run / "final.json")
        exam_txt = self.show_main(f"pack/exams/lineage-{n}.json") if not self.w.dry else None
        exam_obj = json.loads(exam_txt) if exam_txt else load_lineage_exam(n)
        must_final = bool(promos) or terminal_final_always(n, exam_obj)
        if must_final and final is None:
            t = self.w.now()
            # R2-AS2 §1-2 + R2-AS2-A1-void: require persisted RUN/TERMINAL-FINAL agreement + committed gen-1 record
            # (or verified 2-reviewer RUN/VOID-FINAL-DISPOSITION.json on apparatus-only void) before ANY unseal!
            ready_err, void_disp_sha = terminal_final_readiness(n, run, st, self.rule_text(n), exam_obj)
            if ready_err:
                if not (run / "BLOCKED").exists():
                    self.w.write(run / "BLOCKED", f"{iso(t)} lineage {n}: final not started: {ready_err}\n")
                raise Blocked(f"lineage {n}: final not started: {ready_err}")
            fs = d.get("final_starts") or []
            if fs:   # started before and the unit is gone without final.json: resume it (the core resumes from cache)
                recent = [x for x in fs if t - x < CRASH_WINDOW_S]
                if len(recent) >= CRASH_LIMIT:
                    if not (run / "BLOCKED").exists():
                        self.w.write(run / "BLOCKED", f"{iso(t)} lineage {n}: the final failed {len(recent)} times in 2 h; "
                                                      f"retrying hourly. final.log tail:\n{self.tail(run / 'final.log')}\n")
                    if t - fs[-1] < BLOCKED_RETRY_S:
                        raise Blocked(f"lineage {n}: final failed {len(recent)} times in 2 h; retrying hourly")
                elif t - fs[-1] < (60 * 2 ** (len(recent) - 1) if recent else 0):
                    raise Wait(f"lineage {n}: final exited without final.json; backoff")
            self.require_quiet(f"final of lineage {n}")
            why = final_scan_problem(run) if n >= FINAL_SCAN_FROM else None   # D132 condition 3: no sealed final
            if why:                                                             # without the line-by-line scan record
                if not (run / "BLOCKED").exists():
                    self.w.write(run / "BLOCKED", f"{iso(t)} lineage {n}: final not started: {why}\n")
                raise Blocked(f"lineage {n}: final not started: {why}")
            if n >= FINAL_SCAN_FROM and ": final not started: " in self.tail(run / "BLOCKED", 1):
                self.unblock(run / "BLOCKED")   # the refusal's own marker goes once the record passes
            if void_disp_sha:
                mode_note = f" [mandatory terminal final: {VOID_FINAL_LABEL}; disposition {void_disp_sha[:12]}]"
            elif not promos:
                mode_note = " [mandatory terminal final: no promoted change]"
            else:
                mode_note = ""
            self.w.append(run / "final.log", f"{iso(t)} lineages: start final of lineage {n} ({reason}){mode_note}\n")
            # the final's boxes run the lineage's own bundle (its pinned JH_SRC_REF), never the live checkout's HEAD:
            # other workers' commits since the lineage started must not reach its final (era2-freeze-l10, Nov 24)
            r = self.w.lineage_sh(["final", str(n)], env={"JH_SRC_REF": d["src_ref"]} if d.get("src_ref") else None)
            fs.append(t)
            d["final_starts"] = fs[-20:]
            d["end_reason"] = reason
            if void_disp_sha:
                d["void_final_disposition_sha256"] = void_disp_sha
            self.save_dj(n, d)
            self.event(n, {"event": "stop", "reason": reason})
            self.did(f"lineage {n} ended ({reason}); {len(promos)} promotion(s){mode_note}: final started (rc {r.returncode})",
                     "wait for final.json")
            return f"lineage {n}: final started"
        reason = d.get("end_reason") or reason
        champ_id = (st.get("champion") or {}).get("id")
        seed_id = (st.get("seed") or {}).get("id")
        selection_not_tested = bool(
            (isinstance(final, dict) and final.get("selectionNotTested"))
            or d.get("void_final_disposition_sha256")
        )
        no_promoted = selection_not_tested or (not promos) or (bool(seed_id) and champ_id == seed_id)
        # R2-AS2 §2 + R2-AS2-A1-void defense-in-depth: never adopt without a promoted candidate
        adopted = bool(final and final.get("adopt") and not no_promoted)
        label = (VOID_FINAL_LABEL if selection_not_tested else "no promoted change") if (no_promoted and final) else None
        if label and final_incomplete_labels(final):   # R2-AS4-A1 item 3 / R2-AS4-S1: the label gains "incomplete"
            label += ", incomplete"
        rep_report = no_promotion_replicate_report(final) if (no_promoted and isinstance(final, dict)) else None
        spend = core_spend(run)
        if final:
            if no_promoted:
                # Fable #5: do NOT quote heldout_* criteria lines as pass/fail on a no-promotion baseline reference final
                summary = f"not adopted ({label}): promoted_candidate FAIL ({label})"
                if final_incomplete_labels(final):   # R2-AS4-A1 item 3 / R2-AS4-S1: labels only, never a level
                    summary += (f"; held-out incomplete [{incomplete_text(final_incomplete_labels(final), final)}]: "
                                "the final counts as run (sealed once)")
                if rep_report is not None:
                    summary += (
                        f"; baseline reference held-out arms champ={rep_report['champ_heldout']:.4f}, "
                        f"seed={rep_report['seed_heldout']:.4f}, replicate spread={rep_report['replicate_spread']:+.4f}, "
                        f"headline level (lower)={rep_report['headline_level']:.4f}"
                    )
            else:
                summary = final_summary(final)
        else:
            summary = "not adopted: no promotion, so the champion is the seed; no final, the held-out stays sealed"
        scope = final_scope_label(exam_obj) if final else None
        if scope:
            summary = f"{scope}: {summary}"
        fts = ft_summary(run, exam_obj) if exam_txt else None
        fr = sealed_feed_release(run) if (final and not self.w.dry) else None   # R2-AS4-S1 v3: after final.json only
        ended = {"lineage": n, "ended_at": iso(self.w.now()), "reason": reason, "gen": st.get("gen"),
                 **({"sealed_feed_released": fr} if fr else {}),
                 **({"sealed_integrity": ir} if (ir := sealed_integrity_report(run) if final else None) else {}),
                 **({"first_time": fts} if fts else {}),
                 **({"final_scope": scope} if scope else {}),
                 "champion": champ_id, "promotions": promos, "adopted": adopted,
                 **({"no_promoted_change": True, "label": label} if label else {}),
                 **({"selection_not_tested": True,
                     "void_disposition_sha256": (final.get("voidDispositionSha256") if isinstance(final, dict) else None)
                     or d.get("void_final_disposition_sha256")} if selection_not_tested else {}),
                 **({"replicate_report": rep_report} if rep_report is not None else {}),
                 "final": summary, "spend_usd": spend, "examDigest": st.get("examDigest"),
                 **({"sealed_completion": sc_rep} if (sc_rep := sealed_completion_report(run) if final else None) else {}),
                 "checkout": d.get("checkout", str(LIVE))}
        if not final:
            led = run / "change-ledger.jsonl"
            have = led.exists() and any('"lineage-not-adopted"' in ln or '"lineage-adopted"' in ln
                                        for ln in led.read_text().splitlines())
            if not have:
                row = {"schemaVersion": 1, "ts": iso(self.w.now()), "side": "student", "actor": "hegemon",
                       "kind": "lineage-not-adopted", "subject": ended["champion"] or "seed",
                       "summary": f"lineage {n} ended ({reason}) with no promotion: the champion is the seed, no "
                                  "final, the held-out stays sealed", "generation": st.get("gen", 0)}
                self.w.append(led, json.dumps(row) + "\n")
                self.w.append(run / "NOTES.md", f"- {row['ts']} — [student/hegemon] lineage-not-adopted: {row['summary']}\n")
                self.event(n, {"event": "lineage-not-adopted", "champion": ended["champion"], "reason": reason})
        if not d.get("final_starts"):
            self.event(n, {"event": "stop", "reason": reason})
        self.event(n, {"event": "note", "side": "system", "actor": "lineages",
                       "summary": f"lineage {n} ended: {reason}; {'ADOPTED' if adopted else 'not adopted'}"
                                  + (f" ({label})" if label else "")})
        self.release_on_demand(n, d, "lineage ended")   # D64: on-demand boxes go first (lineage 4+, idle ones)
        self.ensure_project_terminal_marker(n, exam_obj, source="end")
        self.w.write(run / "ended.json", json.dumps(ended, indent=1) + "\n")
        if self.w.dry:
            self.virtual_ended[n] = ended
        if (run / "END-REQUEST").exists():
            self.w.remove(run / "END-REQUEST")
        self.unblock(run / "BLOCKED")
        term_why = project_terminal_reason(n, exam_obj)
        next_step = (f"project terminal after lineage {n} (no lineage {n + 1})"
                     if term_why else f"freeze and start lineage {n + 1}")
        self.did(f"lineage {n} ended ({reason}): {'ADOPTED' if adopted else 'not adopted'}", next_step)
        return f"lineage {n}: ended"

    @staticmethod
    def tail(p: Path, k: int = 40) -> str:
        try:
            return "\n".join(p.read_text(errors="replace").splitlines()[-k:])
        except OSError:
            return ""

    # ---- git in the scratch checkout (generated commits) and the live checkout (pulls, freeze, start)
    def scratch_sync(self) -> None:
        if not (SCRATCH / ".git").exists():
            r = self.w.sh(["git", "clone", "-q", REMOTE, str(SCRATCH)], 300)
            if r.returncode:
                raise Blocked(f"cannot clone the scratch checkout {SCRATCH}: {r.stderr[-300:]}")
        if self.w.dry and not (SCRATCH / ".git").exists():
            return
        r = self.w.git(SCRATCH, "fetch", "-q", "origin", mutating=False)
        if r.returncode:
            raise Blocked(f"git fetch in {SCRATCH} failed: {r.stderr[-300:]}")
        self.w.git(SCRATCH, "checkout", "-q", "-f", "--detach", "origin/main")
        self.w.git(SCRATCH, "clean", "-fdq")

    def scratch_repo(self) -> Path:
        return SCRATCH if (SCRATCH / ".git").exists() else LIVE

    def show_main(self, path: str) -> str | None:
        """A file's content on origin/main (read-only; the live checkout's objects in a dry run)."""
        r = self.w.git(self.scratch_repo(), "show", f"origin/main:{path}", mutating=False)
        return r.stdout if r.returncode == 0 else None

    def commit_push(self, message: str, mutate) -> str | None:
        """Apply mutate(repo) on a fresh origin/main in the scratch checkout, commit, push; retried on a race."""
        if self.w.dry:
            self.say(f"  WOULD commit + push from {SCRATCH}: {message}")
            mutate(None)
            return None
        for attempt in range(3):
            self.scratch_sync()
            paths = mutate(SCRATCH)
            if not paths or not self.w.git(SCRATCH, "status", "--porcelain", "--", *paths, mutating=False).stdout.strip():
                return None
            self.w.git(SCRATCH, "add", "--", *paths)
            r = self.w.git(SCRATCH, "commit", "-q", "-m", message)
            if r.returncode:
                raise Blocked(f"commit failed in {SCRATCH}: {r.stderr[-300:]}")
            r = self.w.git(SCRATCH, "push", "-q", "origin", "HEAD:main", timeout=90)
            if r.returncode == 0:
                return self.w.git(SCRATCH, "rev-parse", "--short", "HEAD", mutating=False).stdout.strip()
            self.say(f"push raced (attempt {attempt + 1}): {r.stderr.strip()[-200:]}")
        raise Blocked(f"push of '{message}' failed 3 times")

    def live_dirt(self) -> tuple[list[str], list[str]]:
        r = self.w.git(LIVE, "status", "--porcelain=v1", "--untracked-files=normal", mutating=False)
        if r.returncode:
            raise Blocked(f"git status in {LIVE} failed: {r.stderr[-300:]}")
        vault, other = [], []
        for ln in r.stdout.splitlines():
            code, path = ln[:2], ln[3:]
            if code == "??" and path in LIVE_UNTRACKED_OK:
                continue
            (vault if code.strip() == "M" and VAULT_RECORD.match(path) else other).append(ln)
        return vault, other

    def live_sync(self) -> str:
        """At a boundary only (no jane-lineage-* unit active): commit the final's Vault release records, then
        `git pull --ff-only` (or --rebase over that commit). Any other dirt: BLOCKED."""
        self.require_quiet("pull the live checkout")
        vault, other = self.live_dirt()
        if other:
            self.block(None, f"live checkout {LIVE} is dirty beyond .pi/ and xclaim.pid: {other[:8]}; refusing to pull")
        br = self.w.git(LIVE, "rev-parse", "--abbrev-ref", "HEAD", mutating=False).stdout.strip()
        if br != "main" and not self.w.dry:
            self.block(None, f"live checkout {LIVE} is on '{br}', not main")
        if vault:
            paths = [ln[3:] for ln in vault]
            self.w.git(LIVE, "add", "--", *paths)
            self.w.git(LIVE, "commit", "-q", "-m", f"Vault records from the final ({', '.join(paths)})")
            for _ in range(3):
                if self.w.git(LIVE, "pull", "-q", "--rebase", "origin", "main", timeout=120).returncode:
                    self.w.git(LIVE, "rebase", "--abort")
                    self.block(None, f"rebase of the Vault record commit in {LIVE} failed")
                if self.w.git(LIVE, "push", "-q", "origin", "HEAD:main", timeout=90).returncode == 0:
                    break
            else:
                self.block(None, f"push of the Vault record commit from {LIVE} failed 3 times")
        else:
            r = self.w.git(LIVE, "pull", "-q", "--ff-only", "origin", "main", timeout=120)
            if r.returncode:
                self.block(None, f"git pull --ff-only in {LIVE} failed: {r.stderr[-300:]}")
        return self.w.git(LIVE, "rev-parse", "--short", "HEAD", mutating=False).stdout.strip()

    # ---- between lineages
    def gated(self, n: int, key: str, fn):
        """Run fn(); a Blocked is remembered in RUN/driver.json[key] and re-raised without retrying for an hour."""
        g = self.dj(n).get(key)
        if g and not self.w.dry and self.w.now() - g.get("t", 0) < BLOCKED_RETRY_S:
            self.next = f"retry at {iso(g['t'] + BLOCKED_RETRY_S)}"
            raise Blocked(g.get("why", "?"))
        try:
            out = fn()
        except ArchiveBlocked:   # jh-archive-gate: re-checked every tick, never held for an hour
            raise
        except Blocked as e:
            if not self.w.dry:
                d = self.dj(n)
                d[key] = {"t": self.w.now(), "at": iso(self.w.now()), "why": str(e)}
                self.save_dj(n, d)
            self.next = f"retry at {iso(self.w.now() + BLOCKED_RETRY_S)}"
            raise
        if g and not self.w.dry:
            d = self.dj(n)
            d.pop(key, None)
            self.save_dj(n, d)
        return out

    def boundary(self, m: int) -> str:
        # R2-AS2 §3: sticky project-terminal interlock — after the final lineage ends, NEVER create, freeze,
        # draw, author, commit, push, or start lineage m+1. Return cleanly with zero side effects.
        term_why = project_terminal_reason(m)
        if term_why:
            self.did(f"project terminal at lineage {m} ({term_why}); no lineage {m + 1} will be created or started",
                     f"none (project complete after lineage {m}; follow SHUTDOWN-INVENTORY.md after final archive sync)")
            return f"lineage {m}: project terminal (no lineage {m + 1})"
        return self.gated(m, "boundary_blocked", lambda: self.boundary_steps(m))   # D101: an old budget_stop ends
                                                                                    # nothing: the next lineage starts

    # ---- jh-archive-gate (overseer, Nov 28 22:25Z): the next lineage waits for the previous one's verified archive
    def gate_path(self, m: int) -> Path:
        """The gate's own record (driver/, never lineage m's run dir: an ended lineage's files stay still while its
        archive is verified; verify_sums.py fails on a file written during its run)."""
        return DRIVER_DIR / f"archive-gate-lineage-{m}.json"

    def archive_running(self, m: int, what: str) -> str | None:
        """An archive sync of lineage m (what 'sync': any `archive.sh sync` naming lineage-m, the driver's end-sync unit,
        the path unit's boundary sync, a hand-started one) or its checksum verifier ('verify') running now: its unit or
        pid, else None. Read-only (systemctl list-units, /proc)."""
        pats = ([f"jh-archive-lineage-{m}-end*", f"jh-archive-boundary@lineage-{m}.service"] if what == "sync"
                else [f"jh-archive-{what}-lineage-{m}-*"])
        tool = {"verify": "verify_sums.py", "refresh": "verify_refresh.py"}.get(what)
        units = self.w.active_units(*pats)
        if units:
            return ", ".join(units)
        for argv in self.w.procs():
            j = " ".join(argv)
            if what == "sync" and "archive.sh" in j and " sync " in f" {j} " and (
                    f"lineage-{m}-end" in argv or f"lineage-{m}" in argv):
                return f"pid of `{j[:120]}`"
            if tool and any(x.endswith(tool) for x in argv) and "--lineage" in argv and \
                    argv[argv.index("--lineage") + 1:argv.index("--lineage") + 2] == [str(m)]:
                return f"pid of `{j[:120]}`"
        return None

    def archive_verdict(self, m: int, refresh_after: float | None = None) -> tuple[bool, str, str]:
        """(verified, why, what to start: '' | 'verify' | 'resync' | 'refresh') for lineage m's archive. Verified: a
        waiver file with a reason, or archive/verified/lineage-m.json ok, newer than m's ended.json and than the latest
        lineage-m-end boundary row in INDEX.json (the stamp's own end_sync is that row), and its `refresh`
        (verify_refresh.py: every file changed since the verification is an allow-listed driver file or re-verified)
        ok: one started at or after refresh_after when that is given (the gate), any present one otherwise."""
        waiver = DRIVER_DIR / f"ARCHIVE-WAIVED-lineage-{m}"
        note = ""
        if waiver.exists():
            reason = waiver.read_text(errors="replace").strip()
            if reason:
                return True, f"WAIVED by {waiver}: {reason[:300]}", "waived"
            note = f" ({waiver} is empty: a waiver needs a reason)"
        ended = run_dir(m) / "ended.json"
        em = ended.stat().st_mtime if ended.exists() else (self.w.now() if m in self.virtual_ended else None)
        sp = ARCHIVE_DIR / "verified" / f"lineage-{m}.json"
        st = jload(sp)
        st = st if isinstance(st, dict) else None
        rows = [r for r in ((jload(ARCHIVE_DIR / "INDEX.json", {}) or {}).get("boundaries") or {}).get(f"lineage-{m}", [])
                if isinstance(r, dict) and r.get("reason") == f"lineage-{m}-end"]
        row = rows[-1] if rows else None

        def t_of(x) -> float | None:
            try:
                return parse_iso(str(x)[:19] + "Z")
            except (ValueError, TypeError):
                return None
        row_t = t_of(row.get("ts")) if row else None
        st_t = t_of(st.get("ts")) if st else None
        es = (st or {}).get("end_sync") or {}
        es_t = t_of(es.get("ts")) if isinstance(es, dict) and es.get("ts") else None
        # the stamp's own end sync is the latest row (its `sync done` line comes a second or so after the INDEX row)
        es_latest = es_t is None or row_t is None or es_t >= row_t - 60
        if st and st.get("ok") is True and st_t and em and st_t > em and row_t and st_t >= row_t and es_latest:
            base = (f"{sp.name} ok at {st.get('ts')} ({st.get('files')} files, mismatch {st.get('mismatch')}, missing "
                    f"{st.get('missing')}; end sync {row.get('ts')})")
            ref = st.get("refresh") if isinstance(st.get("refresh"), dict) else {}
            ref_t = t_of(ref.get("started")) if ref else None
            fresh = ref_t is not None and (refresh_after is None or ref_t >= refresh_after)
            if fresh and ref.get("ok") is True:
                return True, (f"verified: {base}; refreshed {ref.get('started')}: {ref.get('changed')} changed since, "
                              f"{len(ref.get('allowlisted') or [])} allow-listed driver files, {ref.get('rehashed')} "
                              f"re-verified"), ""
            if fresh:
                bad = "; ".join(f"{x.get('path')}: {x.get('why')}" for x in (ref.get("bad") or [])[:3])
                return False, (f"{base}, but {ref.get('bad_count', len(ref.get('bad') or []))} file(s) changed since "
                               f"the verification are not in S3 as they are now ({bad}){note}"), "resync"
            if refresh_after is None:
                return True, f"verified: {base}" + ("" if not ref else f"; last refresh {ref.get('started')}"), ""
            run = self.archive_running(m, "refresh")
            if run:
                return False, f"{base}; its refresh is running ({run}){note}", ""
            return False, (f"{base}; waiting for a refresh started after {iso(refresh_after)} (files changed since the "
                           f"verification: allow-listed driver files or re-verified){note}"), "refresh"
        run = self.archive_running(m, "sync")
        if run:
            return False, f"its archive sync is running ({run}); the verifier starts after it{note}", ""
        run = self.archive_running(m, "verify")
        if run:
            return False, f"the checksum verifier is running ({run}){note}", ""
        if row is None or (em and row_t is not None and row_t <= em):
            return False, (f"no lineage-{m}-end sync recorded after its ended.json (INDEX.json boundaries; it died, "
                           f"failed or never ran){note}"), "resync"
        if st is None:
            return False, f"no stamp {sp} (archive/bin/verify_sums.py --lineage {m} --stamp){note}", "verify"
        if st_t is None or st_t < row_t or (em and st_t <= em):
            return False, (f"stamp {st.get('ts')} is older than lineage {m}'s end sync {row.get('ts')} or its "
                           f"ended.json{note}"), "verify"
        if not es_latest:
            return False, (f"stamp {st.get('ts')} verified an earlier end sync ({es.get('ts')}; the latest is "
                           f"{row.get('ts')}){note}"), "verify"
        reasons = [str(x) for x in (st.get("not_ok_because") or ["ok is not true"])]
        why = "; ".join(reasons)[:300]
        # what the archive lacks (a missing or different object, a failed sync or read-back) needs the end sync again;
        # a file that changed during the check (live) or could not be hashed needs only the verifier again
        todo = "resync" if any(re.search(r"mismatch|missing|failures|read-back|boundary row|ok is not true", x)
                               for x in reasons) else "verify"
        return False, f"stamp {st.get('ts')} not ok: {why}{note}", todo

    def archive_end_sync(self, m: int) -> str:
        """Step 6's end-of-lineage sync, unless lineage m is already verified after its end (a sync done by hand before
        the boundary: nothing to redo) or a sync of lineage m is running now (a second one would wait on fast.lock)."""
        if m >= ARCHIVE_GATE_FROM:
            ok, why, _ = self.archive_verdict(m)
            if ok:
                return f"end sync not started: lineage {m}'s archive is already {why[:200]}"
            run = self.archive_running(m, "sync")
            if run:
                return f"end sync not started: a sync of lineage {m} is running ({run})"
        return self.w.archive_sync(m)

    def archive_gate(self, m: int, b: dict, save) -> None:
        """Step 6a (jh-archive-gate): lineage n is neither frozen nor started until lineage m's archive is verified
        (archive_verdict). While it is not: the verifier is started (at most hourly) when neither a sync nor the verifier
        runs, a missing or failed end sync is re-run (at most every 6 h), and ArchiveBlocked says why (LAST.md line 1
        "BLOCKED: lineage m's archive not verified: ..."); the next tick checks again before anything else. Once
        verified (or waived by driver/ARCHIVE-WAIVED-lineage-m with a reason, logged), recorded in b and passed."""
        if m < ARCHIVE_GATE_FROM or b.get("archive_verified"):
            return
        t = self.w.now()
        gp = self.gate_path(m)
        g = jload(gp, {}) or {}
        new_first = "first_t" not in g
        try:   # a refresh must start after this boundary's own steps (step 6's time; else the gate's first check)
            t0 = parse_iso(b["archive_at"]) if b.get("archive_at") else float(g.setdefault("first_t", t))
        except (ValueError, TypeError):
            t0 = float(g.setdefault("first_t", t))
        new_first = new_first and "first_t" in g
        ok, why, todo = self.archive_verdict(m, refresh_after=t0)
        if ok:
            b["archive_verified"] = {"at": iso(t), "how": why}
            save()
            g.update({"passed": iso(t), "how": why})
            self.w.write(gp, json.dumps(g, indent=1) + "\n")
            self.event(m, {"event": "note", "side": "system", "actor": "lineages", "subject": "archive-gate",
                           "summary": f"boundary {m} -> {m + 1}: lineage {m}'s archive {why}"})
            if todo == "waived":
                row = {"schemaVersion": 1, "ts": iso(t), "side": "teacher", "actor": "lineages", "kind": "note",
                       "subject": "archive-gate", "summary": f"lineage {m + 1} starts without a verified archive of "
                                                             f"lineage {m}: {why}"}
                self.w.append(run_dir(m) / "change-ledger.jsonl", json.dumps(row) + "\n")
                self.w.append(DRIVER_DIR / "driver.log", f"{iso(t)} archive gate {m} -> {m + 1}: {why}\n")
            self.say(f"archive gate {m} -> {m + 1}: passed ({why})")
            return
        acted, started = "", False
        if todo == "verify":
            if t - float(g.get("verify_t", 0)) >= VERIFY_RETRY_S:
                k = int(g.get("verify_attempts", 0)) + 1
                st = jload(ARCHIVE_DIR / "verified" / f"lineage-{m}.json", {}) or {}
                out = Path(st.get("verify_out") or ARCHIVE_DIR / "verified" / f"work-lineage-{m}")
                res = self.w.archive_verify(m, k, out)
                g.update({"verify_t": t, "verify_at": iso(t), "verify_attempts": k, "verify": res})
                acted, started = f"; {res}", True
                self.did(f"archive gate {m} -> {m + 1}: {res}", f"wait for lineage {m}'s verified stamp")
            else:
                acted = f"; the verifier is started again at {iso(float(g['verify_t']) + VERIFY_RETRY_S)}"
        elif todo == "refresh":
            if t - float(g.get("refresh_t", 0)) >= REFRESH_RETRY_S:
                k = int(g.get("refresh_attempts", 0)) + 1
                res = self.w.archive_refresh(m, k)
                g.update({"refresh_t": t, "refresh_at": iso(t), "refresh_attempts": k, "refresh": res})
                acted, started = f"; {res}", True
                self.did(f"archive gate {m} -> {m + 1}: {res}", f"wait for lineage {m}'s refreshed stamp")
            else:
                acted = f"; the refresh is started again at {iso(float(g['refresh_t']) + REFRESH_RETRY_S)}"
        elif todo == "resync":
            last = float(g.get("resync_t", 0))
            if str(b.get("archive", "")).startswith("archive sync started") and b.get("archive_at"):
                last = max(last, parse_iso(b["archive_at"]))   # step 6's own start counts as the first try
            g.setdefault("resync_t", last)
            if t - last >= END_RESYNC_S:
                k = int(g.get("resync_attempts", 0)) + 1
                res = self.w.archive_sync(m)
                g.update({"resync_t": t, "resync_at": iso(t), "resync_attempts": k, "resync": res})
                acted, started = f"; end sync re-run ({res})", True
                self.did(f"archive gate {m} -> {m + 1}: end sync re-run ({res})", f"wait for lineage {m}'s end sync")
            else:
                acted = f"; the end sync is re-run at {iso(last + END_RESYNC_S)}"
        msg = f"lineage {m}'s archive not verified: {why}{acted}"
        if g.get("why") != why or started or new_first:   # the record changes only on news (driver/, not the run dir)
            g.update({"why": why, "since": g.get("since") if g.get("why") == why else iso(t), "checked": iso(t)})
            self.w.write(gp, json.dumps(g, indent=1) + "\n")
        if self.w.dry:
            self.say(f"ARCHIVE GATE (dry run; a real tick blocks here): {msg}")
            return
        self.next = (f"the driver re-checks every tick; override: write a reason into "
                     f"{DRIVER_DIR / f'ARCHIVE-WAIVED-lineage-{m}'}")
        raise ArchiveBlocked(msg)

    def retire_budget_stop(self, n: int, d: dict, txt: str) -> str:
        """D101 (no budget): RUN/STOP `budget: ...` was the retired spend tracker's (nothing writes it any more) and has
        no owner. Renamed to STOP.retired-budget-<UTC> (kept), noted in the change ledger and events; the lineage goes
        on: a running core never sees it, a stopped one is resumed by the normal STOP-lifted path."""
        run = run_dir(n)
        dest = run / f"STOP.retired-budget-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(self.w.now()))}"
        if self.w.dry:
            self.say(f"  WOULD rename {run / 'STOP'} -> {dest.name} (D101: a retired budget STOP)")
        else:
            (run / "STOP").rename(dest)
            row = {"schemaVersion": 1, "ts": iso(self.w.now()), "side": "teacher", "actor": "lineages", "kind": "note",
                   "subject": "budget", "summary": f"D101 (no budget): retired budget STOP set aside as {dest.name}: "
                                                   f"{txt[:200]}"}
            self.w.append(run / "change-ledger.jsonl", json.dumps(row) + "\n")
            self.event(n, {"event": "note", "side": "system", "actor": "lineages", "summary": row["summary"]})
        d.pop("stop_seen", None)          # no owner to wait for: no STOP-lifted grace
        d.pop("stop_absent_since", None)
        self.save_dj(n, d)
        self.did(f"lineage {n}: retired budget STOP set aside ({dest.name}); D101: no budget", f"watch jane-lineage-{n}")
        return f"lineage {n}: retired budget STOP set aside (D101)"

    def refreeze(self, n: int, why: str, tag: str | None = None) -> int:
        """`lineages.py refreeze N --why TEXT [--tag T] [--dry-run]` (D104's hand procedure as a command): re-freeze
        lineage n, already frozen at the m -> n boundary (m = n-1 ended), after a change to its exam or rule and before any
        generation verdict. Refused while jane-lineage-n (or a helper, or its freeze) is active, when lineage m has not
        ended, when lineage n+1 exists, or when lineage n has a generation record. Under the driver's tick lock: lineage
        n's started files (ADOPTION-RULE.md, state, logs, rounds, gens, evals, conformance, its driver.json and the full
        events.jsonl) move to runs/lineage-n/_void-<tag>/; change-ledger.jsonl, freeze.log, the seed dirs and the events
        before the last freeze stay; driver.json keeps the boundary's keys (planned, checkout, seed, previous); lineage
        m's boundary block loses its freeze fields (a copy: driver.json.void-<tag>). Then the boundary runs again: its
        exam steps are recorded so they are skipped (D104), so it does the live sync, the checklist and the freeze, and
        stops there: the driver starts lineage n at its next tick (digest verified as at every start). 0 = frozen."""
        m = n - 1
        rm, rn = run_dir(m), run_dir(n)
        tag = tag or f"refreeze-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(self.w.now()))}"
        refuse = []
        busy = self.w.active_units(f"jane-lineage-{n}.service", f"jane-lineage-{n}-*", f"jh-freeze-lineage-{n}.service")
        if busy:
            refuse.append(f"{', '.join(busy)} active: stop the lineage first (systemctl --user stop jane-lineage-{n})")
        if not (rm / "ended.json").exists():
            refuse.append(f"lineage {m} has not ended (no {rm / 'ended.json'})")
        if not rn.is_dir():
            refuse.append(f"no {rn}")
        if run_dir(n + 1).exists():
            refuse.append(f"{run_dir(n + 1)} exists")
        recs = sorted(str(p.relative_to(rn)) for p in rn.glob("gens/gen-*/record.json")) if rn.is_dir() else []
        if recs:
            refuse.append(f"lineage {n} has generation verdicts ({', '.join(recs)}): a re-freeze voids nothing measured")
        if (DRIVER_DIR / "HOLD-boundary").exists():
            refuse.append(f"{DRIVER_DIR / 'HOLD-boundary'} exists: the boundary is held")
        void = rn / f"_void-{tag}"
        if void.exists():
            refuse.append(f"{void} exists (pick another --tag)")
        if not why.strip():
            refuse.append("--why is empty")
        if refuse:
            self.say(f"refreeze {n}: REFUSED: " + "; ".join(refuse))
            return 2
        with tick_lock(wait_s=300, enabled=not self.w.dry) as got:
            if not got and not self.w.dry:
                self.say(f"refreeze {n}: REFUSED: the driver's tick lock {DRIVER_DIR / 'tick.lock'} stayed busy 300 s")
                return 2
            dm = self.dj(m)
            b = dm.get("boundary") or {}
            cut = str(b.get("frozen") or "")[:19]   # the events before the last freeze stay (the seed's records)
            keep = {"change-ledger.jsonl", "freeze.log", "seed-library", "seed-library.json", "seed-harness",
                    "seed-harness-patch", "events.jsonl", "driver.json"}
            moved = sorted(p.name for p in rn.iterdir() if p.name not in keep and not p.name.startswith("_void-"))
            dn = self.dj(n)
            dn_new = {k: dn[k] for k in REFREEZE_KEEP if k in dn}
            evs = (rn / "events.jsonl").read_text().splitlines(keepends=True) if (rn / "events.jsonl").exists() else []
            kept = [e for e in evs if cut and str((json.loads(e) if e.strip() else {}).get("ts", ""))[:19] < cut]
            popped = {k: b[k] for k in REFREEZE_POP if k in b}
            t = iso(self.w.now())
            summary = (f"lineage {n} re-frozen ({tag}): {why.strip()[:300]}; its started files moved to {void.name}/ "
                       f"({', '.join(moved) or 'none'}), {len(evs) - len(kept)} of {len(evs)} events with them (the "
                       f"{len(kept)} before the freeze at {cut or '?'} stay); lineage {m}'s boundary freeze fields "
                       f"{sorted(popped)} popped; the boundary re-runs: live sync, checklist, freeze; the driver starts it")
            if self.w.dry:
                self.say(f"  WOULD move {moved} from {rn} to {void}")
                self.say(f"  WOULD keep {len(kept)} of {len(evs)} events (before {cut or '?'}); driver.json keys {sorted(dn_new)}")
                self.say(f"  WOULD pop {sorted(popped)} from {rm / 'driver.json'} boundary (copy driver.json.void-{tag})")
            else:
                void.mkdir()
                for name in moved:
                    (rn / name).rename(void / name)
                for name in ("events.jsonl", "driver.json"):
                    if (rn / name).exists():
                        shutil.copy2(rn / name, void / name)
                self.w.write(rn / "events.jsonl", "".join(kept))
                self.save_dj(n, dn_new)
                shutil.copy2(rm / "driver.json", rm / f"driver.json.void-{tag}")
                for k in popped:
                    b.pop(k, None)
                dm["boundary"] = b
                self.save_dj(m, dm)
                row = {"schemaVersion": 1, "ts": t, "side": "teacher", "actor": "lineages", "kind": "note",
                       "subject": "refreeze", "generation": 0, "summary": summary}
                self.w.append(rn / "change-ledger.jsonl", json.dumps(row) + "\n")
                self.w.append(DRIVER_DIR / "driver.log", f"{t} {summary}\n")
            self.say(summary)
            self.no_start = True
            try:
                out = self.boundary_steps(m)
            except (Blocked, Wait) as e:
                self.say(f"refreeze {n}: the boundary stopped: {e}")
                return 1
            finally:
                self.no_start = False
            self.say(out)
            return 0

    def boundary_steps(self, m: int) -> str:
        n = m + 1
        rm, rn = run_dir(m), run_dir(n)
        dm = self.dj(m)
        hold = DRIVER_DIR / "HOLD-boundary"
        if hold.exists():   # an operator hold: lineage n's exam is still being finished; m's crash restarts are unaffected
            noted = (dm.get("hold_noted"), dm.get("hold_seen"))
            why, max_s = read_hold(hold)
            ended_at = (jload(rm / "ended.json", {}) or self.virtual_ended.get(m) or {}).get("ended_at")
            t_end = parse_iso(ended_at) if ended_at else None
            t_end = t_end if t_end is not None else float(dm.setdefault("hold_seen", self.w.now()))
            if not dm.get("hold_noted"):   # the hold's reason and expiry go to lineage m's ledger once
                row = {"schemaVersion": 1, "ts": iso(self.w.now()), "side": "teacher", "actor": "lineages",
                       "kind": "note", "subject": "boundary-hold",
                       "summary": f"boundary {m} -> {n} held: {why}; the hold expires at {iso(t_end + max_s)} "
                                  f"({max_s / 3600:g} h after lineage {m} ended), then lineage {n} starts without it"}
                self.w.append(rm / "change-ledger.jsonl", json.dumps(row) + "\n")
                self.w.append(rm / "NOTES.md", f"- {row['ts']} — [teacher/lineages] note: {row['summary']}\n")
                dm["hold_noted"] = iso(self.w.now())
            if self.w.now() - t_end < max_s:   # never stop: a hold expires max_s after lineage m ended
                if (dm.get("hold_noted"), dm.get("hold_seen")) != noted:   # only a change is written: an ended
                    self.save_dj(m, dm)   # lineage's run dir stays still while held (verify_sums.py: no live file)
                left = int((max_s - (self.w.now() - t_end)) / 60)
                self.next = f"remove {hold} to run the boundary {m} -> {n} (the hold expires in {left} min)"
                raise Wait(f"boundary {m} -> {n} held by {hold.name} (expires in {left} min): {why}")
            gone = DRIVER_DIR / f"HOLD-boundary.expired-{iso(self.w.now()).replace(':', '')}"
            hold.rename(gone)
            row = {"schemaVersion": 1, "ts": iso(self.w.now()), "side": "teacher", "actor": "lineages",
                   "kind": "note", "subject": "boundary-hold",
                   "summary": f"hold expired, starting lineage {n} without what it waited for ({why}); the hold lapsed "
                              f"{max_s / 3600:g} h after lineage {m} ended (never stop); the missing piece goes "
                              f"into lineage {n + 1}'s exam"}
            self.w.append(rm / "change-ledger.jsonl", json.dumps(row) + "\n")
            self.w.append(rm / "NOTES.md", f"- {row['ts']} — [teacher/lineages] note: {row['summary']}\n")
            self.event(m, {"event": "note", "side": "teacher", "actor": "lineages", "summary": row["summary"]})
            self.did(f"boundary {m} -> {n}: hold expired {max_s / 3600:g} h after lineage {m} ended ({why}); "
                     f"proceeding without it", f"the boundary {m} -> {n}")
        dm.pop("boundary_blocked", None)
        b = dm.setdefault("boundary", {})
        ended = jload(rm / "ended.json", {}) or self.virtual_ended.get(m) or {}
        save = lambda: self.save_dj(m, dm)  # noqa: E731
        if b.get("archive"):   # jh-archive-gate: step 6 ran; while m's archive is not verified only the check runs
            self.archive_gate(m, b, save)   # (steps 1-6 are not redone); ArchiveBlocked until it passes
        self.require_quiet(f"boundary {m} -> {n}")
        self.scratch_sync()
        if n >= HAND_EXAM_FROM and self.show_main(f"pack/exams/lineage-{n}.json") is None:
            why = (f"boundary {m} -> {n}: no pack/exams/lineage-{n}.json on origin/main (scripts/era2.py plan --write): "
                   f"from lineage {HAND_EXAM_FROM} on the driver never starts a lineage on a generated copy of lineage "
                   f"{m}'s exam; nothing is committed, the boundary waits for the exam or a ruling (Hegemon)")
            self.event(m, {"event": "note", "side": "teacher", "actor": "lineages", "subject": "boundary-no-exam",
                           "summary": why})
            self.block(m, why)   # LAST.md line 1 "BLOCKED: ...", driver/BLOCKED; retried hourly (gated)
        # 1. lineage m's STATUS: the outcome
        if not b.get("status_ended"):
            self.commit_push(f"lineage {m} STATUS: ended ({ended.get('reason', '?')[:60]}; "
                             f"{'adopted' if ended.get('adopted') else 'not adopted'})",
                             lambda repo: self.status_ended(repo, m, ended))
            b["status_ended"] = iso(self.w.now())
            save()
        # 2. adopted: the champion's harness becomes jane/ on main (after the final, before the freeze)
        st = jload(rm / "state.json", {}) or {}
        champ = st.get("champion") or {}
        if ended.get("adopted") and not b.get("harness_commit"):
            files = adoptable_files(champ.get("files") or {})
            if not set(HARNESS_FILES) <= set(files) <= set(HARNESS_FILES) | OPTIONAL_HARNESS_FILES:
                self.block(m, f"lineage {m}'s champion {champ.get('id')} does not carry the 4 harness files")
            sha = self.commit_push(f"lineage {m} adopted: champion {champ.get('id')} \"{champ.get('label', '')}\" "
                                   f"harness into jane/ (the seed of lineage {n})",
                                   lambda repo: self.write_harness(repo, files))
            b["harness_commit"] = sha or "unchanged"
            save()
        # 3. the seed library (it goes into the rule). No budget (D101): no spend read, no --max-usd
        seed = self.seed(m, n, ended, st, b)
        save()
        # 3b. D81: lineage n's pre-registered boundary patch (frozen files) lands now: lineage m has ended, n is not frozen
        self.boundary_patch(m, n, b)
        save()
        # 4. the exam: a hand-written pack/exams/lineage-n.json wins; else lineage m's, copied
        exam_m_txt = self.show_main(f"pack/exams/lineage-{m}.json") or self.show_main("pack/exam.json")
        if exam_m_txt is None:
            self.block(m, f"no exam for lineage {m} on origin/main")
        exam_m = json.loads(exam_m_txt)
        exam_n_txt = self.show_main(f"pack/exams/lineage-{n}.json")
        final = self.exam_final(n, json.loads(exam_n_txt) if exam_n_txt else None, b)
        if final:   # D104: built once; after the Vault's draw its task lists are never recomputed
            exam_n = json.loads(exam_n_txt)
            self.say(f"lineage {n}'s exam is final ({final}): graduation, era-2 rotation and trim, the pool join, D90 "
                     f"and the carry are not recomputed; origin/main's pack/exams/lineage-{n}.json is used as it is")
        elif exam_n_txt is None:
            exam_n = generated_exam(m, n, exam_m, self.w.now())
            self.commit_push(f"lineage {n} exam: lineage {m}'s exam unchanged (generated by scripts/lineages.py; "
                             "fresh Vault draw at the freeze)",
                             lambda repo: self.write_json_file(repo, f"pack/exams/lineage-{n}.json", exam_n))
            b["exam"] = "generated"
        else:
            exam_n = json.loads(exam_n_txt)
            b.setdefault("exam", "hand-written")
        save()
        # 4b. graduation (D44, keyed on lineage m's exam having a drawn first_time block); once (D104)
        if not final:
            exam_n = self.graduate(m, n, exam_m, exam_n, b)
            if not self.w.dry:
                b["exam_final"] = {"at": iso(self.w.now())}
            save()
        # 5. the rule template: a hand-written pack/ADOPTION-RULE.lineage-n.md wins; else generated from lineage m's
        if self.show_main(f"pack/ADOPTION-RULE.lineage-{n}.md") is None:
            tpl = None
            for k in range(m, 0, -1):
                tpl = self.show_main(f"pack/ADOPTION-RULE.lineage-{k}.md")
                if tpl is not None:
                    break
            if tpl is None:
                self.block(m, "no ADOPTION-RULE template on origin/main")
            text = generated_rule(tpl, k, n, exam_m, exam_n, seed["desc"])
            self.commit_push(f"lineage {n} ADOPTION-RULE template (generated from lineage {k}'s: exam diff, seed)",
                             lambda repo: self.write_text_file(repo, f"pack/ADOPTION-RULE.lineage-{n}.md", text))
            b["rule"] = "generated"
        else:
            b.setdefault("rule", "hand-written")   # D101: a `--max-usd` in it is not passed to the start
        save()
        # 6. the live checkout: pull at the boundary (nothing runs), then the archive's end-of-lineage sync
        commit = self.live_sync()
        b["live_commit"] = commit
        save()
        if not b.get("archive"):
            b["archive"] = self.archive_end_sync(m)
            b["archive_at"] = iso(self.w.now())
            save()
        # 6a. jh-archive-gate: no freeze, no start of lineage n before lineage m's archive is verified
        self.archive_gate(m, b, save)
        # 6b. the boundary checklist (D104): generation 1's required candidates; the exam-conformance host rows
        self.boundary_checklist(m, n, seed)
        # 7. freeze lineage n in the live checkout (the digest depends on the checkout path)
        dn = self.dj(n)
        rule_n_txt = self.show_main(f"pack/ADOPTION-RULE.lineage-{n}.md") or ""
        plan_gens = rule_generations(rule_n_txt)
        plan_cands = DEFAULTS["candidates"]
        horizon_n = terminal_horizon(n, rule_n_txt, exam_n)
        if horizon_n is not None:
            plan_gens, plan_cands = horizon_n
        dn.update({"planned": {"generations": plan_gens, "candidates": plan_cands, "bar": DEFAULTS["bar"]},
                   "checkout": str(LIVE), "seed": seed, "previous": m})
        if not self.w.dry:
            rn.mkdir(parents=True, exist_ok=True)
        self.save_dj(n, dn)
        attempts = b.setdefault("freeze_attempts", 0)
        for attempt in range(3):
            self.w.append(rn / "freeze.log", f"{iso(self.w.now())} lineages: freeze lineage {n} (attempt {attempts + attempt + 1})\n")
            rc = self.w.freeze(n, {"JH_SEED_DESC": seed["desc"], "JH_FREEZE_MAX_USD": NO_MAX_USD}, rn / "freeze.log")
            tail = self.tail(rn / "freeze.log", 15)
            if rc == 0:
                break
            if "HEAD is not origin/main" in tail and attempt < 2:
                self.live_sync()
                continue
            b.update({"freeze_rc": rc, "freeze_at": iso(self.w.now()), "freeze_tail": tail,
                      "freeze_attempts": attempts + attempt + 1})
            save()
            raise Blocked(f"scripts/freeze.sh {n} failed (rc {rc}); freeze.log: {tail[-400:]}")
        b.update({"freeze_rc": 0, "frozen": iso(self.w.now()), "freeze_attempts": attempts + attempt + 1})
        save()
        # D108 rule 12: a freeze (or re-freeze) purges every running box, lane and authoring alike, of the tasks it seals,
        # and is not done until a listing of every running box shows none left (stage purge-packages --sealed-all: the ids
        # come from the frozen exam's committed revisions and are never printed; a lane box where a live process uses
        # one refuses, rc 3)
        rc_s = self.w.sealed_purge(n, rn / "freeze.log")
        b.update({"sealed_purge_rc": rc_s, "sealed_purge_at": iso(self.w.now())})
        save()
        if rc_s != 0:
            raise Blocked(f"D108 rule 12: lineage {n}'s sealed tasks are not off every box (stage purge-packages rc "
                          f"{rc_s}: 1 = some left, 3 = a lane box refused); freeze.log has the per-box lines")
        if (jload(LIVE / "pack" / "exams" / f"lineage-{n}.json", {}) or {}).get("task_packages") == "per_cell" \
                and not b.get("old_bundle_purge_at"):   # D108 rule 7: before generation 0's gate; never blocks
            rc_o = self.w.old_bundle_purge(n, rn / "freeze.log")
            b.update({"old_bundle_purge_rc": rc_o, "old_bundle_purge_at": iso(self.w.now())})
            save()
            if rc_o != 0:
                self.say(f"lineage {n}: the jh-l1 old-bundle purge returned rc {rc_o} (freeze.log); the per-cell "
                         "conformance row may report old bundles as history (CONFORMANCE-REVIEW); not a hold")
        self.did(f"lineage {n} frozen from {LIVE} (seed: {seed['desc'][:120]}; no --max-usd, D101)",
                 f"verify the digest and start lineage {n}")
        if self.w.dry:
            self.say(f"  (dry run: lineage {n} would now be frozen; then: verify the exam digest (rule == freeze.log == "
                     f"`cli.ts domains` in {LIVE}), lineage.sh start {n} --generations "
                     f"{dn['planned']['generations']} --candidates {dn['planned']['candidates']} "
                     f"--bar {dn['planned']['bar']:g}, enable jh-archive-boundary@lineage-{n}.path, "
                     f"push lineages/lineage-{n}/STATUS.md)")
            return f"boundary {m} -> {n}: (dry run) would freeze and start lineage {n}"
        if getattr(self, "no_start", False):   # refreeze: the driver starts it at its next tick
            return f"lineage {n} frozen; the driver starts it at its next tick"
        return self.start(n)

    def checklist_repo(self, n: int) -> tuple[Path, Path, str]:
        """(code checkout, lineage n's exam file, note) for the boundary checklist: the live checkout (pulled at the
        boundary); in a dry run the scratch checkout when its HEAD is origin/main (nothing was pulled), and the exam as
        origin/main has it."""
        repo = LIVE
        if self.w.dry:
            s = self.scratch_repo()
            h = self.w.git(s, "rev-parse", "HEAD", mutating=False).stdout.strip()
            o = self.w.git(s, "rev-parse", "origin/main", mutating=False).stdout.strip()
            repo = s if h and h == o else LIVE
        exam = repo / f"pack/exams/lineage-{n}.json"
        main_txt = self.show_main(f"pack/exams/lineage-{n}.json")
        if main_txt is not None and (not exam.exists() or exam.read_text() != main_txt):
            tmp = Path(tempfile.mkdtemp(prefix=f"jh-checklist-{n}-")) / exam.name
            tmp.write_text(main_txt)
            return repo, tmp, f"code {repo}, exam from origin/main (the checkout's differs)"
        return repo, exam, f"code and exam {repo}"

    def gen1_required(self, n: int, repo: Path, exam_path: Path, seed: dict) -> tuple[list[dict] | None, str]:
        """Generation 1's required drafts of lineage n (the pack's requiredDrafts on the new exam and the seed harness)."""
        hd = run_dir(n) / "seed-harness"
        champ = tree_files(hd) if seed.get("harness_dir") and hd.is_dir() else tree_files(repo / "jane")
        with tempfile.TemporaryDirectory(prefix="jh-req-") as td:
            cf = Path(td) / "champion.json"
            cf.write_text(json.dumps(champ))
            empty = Path(td) / "run"   # a fresh lineage: no generation of its own, nothing carried yet
            empty.mkdir()
            # the pack imports the core as ../../hegemon/core: lay the checkout and the core (lineage.sh's HEGEMON_CORE,
            # ~/src/hegemon) side by side, whatever the checkout's own parent holds (the driver checkout's has none)
            (Path(td) / "jh").symlink_to(repo)
            (Path(td) / "hegemon").symlink_to(CORE.resolve().parent.parent)
            r = self.w.sh(["node", "--preserve-symlinks", "--input-type=module", "-e", REQUIRED_JS], 180, cwd=repo,
                          mutating=False, env={"JH_EXAM": str(exam_path), "JH_REQ_PACK": str(Path(td) / "jh/pack/pack.ts"),
                                               "JH_REQ_CHAMPION": str(cf), "JH_REQ_RUN": str(empty)})
        m_ = re.search(r"^JH-REQUIRED (.*)$", r.stdout or "", re.M)
        if r.returncode or not m_:
            return None, f"rc {r.returncode}: {((r.stderr or r.stdout) or '').strip()[-300:]}"
        return json.loads(m_.group(1)), ""

    def conformance_rows(self, n: int, repo: Path, exam_path: Path) -> tuple[list[dict] | None, str]:
        """stage/conformance.py host_checks on lineage n's exam (its readers and compile path, nothing launched) and the
        night's use-time checks on the sets it names (USETIME_PY, D106), in the environment lineage.sh gives the core
        (JH_EXAM, JH_LAB_COMMIT from the exam, JH_BASE_LIBRARY). Rows {key, want, have, ok}; ok None = not run."""
        try:
            exam = json.loads(exam_path.read_text())
        except (OSError, ValueError) as e:
            return None, f"exam unreadable: {e}"
        env = {"JH_EXAM": str(exam_path), "PYTHONPATH": str(repo), "OMP_NUM_THREADS": "2"}
        if exam.get("lab_commit"):
            env["JH_LAB_COMMIT"] = str(exam["lab_commit"])
        if (run_dir(n) / "seed-library").is_dir():
            env["JH_BASE_LIBRARY"] = str(run_dir(n) / "seed-library")
        r = self.w.sh(["python3", "-c", CONFORMANCE_PY, str(exam_path), str(run_dir(n))], 300, cwd=repo,
                      env=env, mutating=False)
        m_ = re.search(r"^JH-CONFORMANCE (.*)$", r.stdout or "", re.M)
        host_err = "" if m_ and not r.returncode else f"rc {r.returncode}: {((r.stderr or r.stdout) or '').strip()[-300:]}"
        rows = [] if host_err else json.loads(m_.group(1))
        u = self.w.sh(["python3", "-c", USETIME_PY, str(exam_path)], 600, cwd=repo, env=env, mutating=False)
        mu = re.search(r"^JH-USETIME (.*)$", u.stdout or "", re.M)
        rows += json.loads(mu.group(1)) if mu and not u.returncode else [
            {"where": "use-time", "key": "the night's use-time checks", "want": "ok", "ok": None,
             "have": f"could not run (rc {u.returncode}: {((u.stderr or u.stdout) or '').strip()[-200:]})"}]
        if exam_path.parent != repo / "pack/exams":   # a dry run's origin/main copy: the JH_EXAM-file row reads
            rows = [x for x in rows if not str(x.get("key", "")).startswith("JH_EXAM is ")]   # the checkout's file
        if host_err and all(x.get("ok") is None for x in rows):
            return None, host_err
        if host_err:
            rows.insert(0, {"where": "host", "key": "exam conformance host rows", "want": "ok", "ok": None,
                            "have": f"could not run ({host_err[:200]})"})
        return rows, ""

    def checklist_failed(self, what: str) -> None:
        """A checklist row that could not run (D104/D106, Hegemon): said loudly; at a real boundary or start it stops
        (Blocked, retried hourly); JH_BOUNDARY_CHECKLIST=0 is the operator's switch to go on without it."""
        self.say(f"CHECKLIST FAILED TO RUN: {what}")
        if not self.w.dry:
            raise Blocked(f"boundary checklist FAILED TO RUN: {what}; not freezing or starting into an unchecked exam "
                          "(fix it, or JH_BOUNDARY_CHECKLIST=0 in the driver's environment to go on without it)")

    def conformance_gate(self, n: int, repo: Path, exam_path: Path, when: str) -> None:
        """Generation 0's checks on lineage n's exam (conformance host rows + the night's use-time checks) printed
        want/have. A mismatch: the driver neither freezes nor starts lineage n into it (Blocked; a dry run says
        `CONFORMANCE: ...`); a check that cannot run: FAILED TO RUN, the same. JH_CONFORMANCE=0 (the core's switch) or
        JH_BOUNDARY_CHECKLIST=0 turn it off, said in one line."""
        if os.environ.get("JH_CONFORMANCE") == "0" or os.environ.get("JH_BOUNDARY_CHECKLIST") == "0":
            self.say(f"generation 0 checks ({when}): OFF (JH_CONFORMANCE=0 or JH_BOUNDARY_CHECKLIST=0)")
            return
        rows, err = self.conformance_rows(n, repo, exam_path)
        if rows is None:
            self.checklist_failed(f"generation 0 checks of lineage {n} ({when}): {err}")
            return
        bad = [x for x in rows if x.get("ok") is False]
        unrun = [x for x in rows if x.get("ok") is None]
        self.say(f"exam conformance host rows and the night's use-time checks ({when}, lineage {n}): "
                 f"{len(rows) - len(bad) - len(unrun)} of {len(rows)} ok"
                 + (f", {len(unrun)} FAILED TO RUN" if unrun else ""))
        for x in rows:
            self.say(f"  {'ok      ' if x.get('ok') else 'FAILED TO RUN' if x.get('ok') is None else 'MISMATCH'} "
                     f"{x.get('key')}: want {json.dumps(x.get('want'), default=str)[:100]} | have "
                     f"{json.dumps(x.get('have'), default=str)[:140]}")
        if bad:
            why = (f"lineage {n}'s exam fails {len(bad)} generation-0 check(s) (conformance host rows / the night's "
                   f"use-time checks, {when}): "
                   + "; ".join(f"{x.get('key')}: want {json.dumps(x.get('want'), default=str)[:80]} have "
                               f"{json.dumps(x.get('have'), default=str)[:80]}" for x in bad[:4])
                   + f"; lineage {n} is not started into it (fix it on main; the driver retries hourly)")
            if self.w.dry:
                self.say(f"CONFORMANCE: {why}")
            else:
                raise Blocked(why)
        if unrun:
            self.checklist_failed(f"lineage {n} ({when}): " + "; ".join(
                f"{x.get('key')}: {str(x.get('have'))[:120]}" for x in unrun[:4]))

    def boundary_checklist(self, m: int, n: int, seed: dict) -> None:
        """D104/D106, before the freeze: what generation 1 of lineage n will be forced to contain (the pack's own
        requiredDrafts on the new exam and seed; each start library and whether the seed library descends from it), then
        generation 0's checks (conformance host rows, the night's use-time checks). A mismatch or a row that cannot run:
        no freeze (Blocked at a real boundary; said in a dry tick). JH_BOUNDARY_CHECKLIST=0: off, said in one line."""
        if os.environ.get("JH_BOUNDARY_CHECKLIST") == "0":
            self.say(f"boundary checklist {m} -> {n}: OFF (JH_BOUNDARY_CHECKLIST=0)")
            return
        try:
            repo, exam_path, note = self.checklist_repo(n)
        except Exception as e:  # noqa: BLE001
            self.checklist_failed(f"boundary checklist {m} -> {n}: could not prepare ({type(e).__name__}: {e})")
            return
        self.say(f"boundary checklist {m} -> {n} ({note}):")
        try:
            drafts, err = self.gen1_required(n, repo, exam_path, seed)
            exam = json.loads(exam_path.read_text())
            lines = required_lines(drafts, exam, seed) if drafts is not None else []
        except Exception as e:  # noqa: BLE001
            drafts, err, lines = None, f"{type(e).__name__}: {e}", []
        for ln in lines:
            self.say(f"  {ln}")
        if not self.w.dry and lines:
            self.w.append(DRIVER_DIR / "driver.log", f"{iso(self.w.now())} boundary {m} -> {n}: " + " ".join(
                x.strip() for x in lines) + "\n")
        if drafts is None:
            self.checklist_failed(f"generation 1 required candidates of lineage {n}: could not ask the pack ({err[:300]})")
        self.conformance_gate(n, repo, exam_path, "before the freeze")

    def boundary_patch(self, m: int, n: int, b: dict) -> None:
        """D81: lineage n's pre-registered boundary patch, lineages/lineage-n/boundary.patch on origin/main: a `git diff`
        of frozen files (e.g. stage/exam.py) that may change only between lineages (the core refuses a drifted exam
        digest at every generation). Applied once, here: lineage m has ended (no lineage unit is active) and lineage n's
        exam is not yet written, pulled into the live checkout or frozen. `git apply --check` first; already applied
        (the reverse applies) -> nothing to commit; a patch that does not apply -> Blocked with git's reason (LAST.md,
        retried hourly). Commit "lineage n boundary patch (<the patch's first line>)"; lineage n's change ledger and
        the driver log record it. No patch file: nothing."""
        if b.get("boundary_patch"):
            return
        rel = BOUNDARY_PATCH.format(n=n)
        text = self.show_main(rel)
        if text is None:
            return
        files = patch_files(text)
        if not files:
            raise Blocked(f"lineage {n}'s boundary patch {rel} is not a git diff (no `diff --git a/X b/X` header)")
        bad = [f for f in files if f.startswith("/") or ".." in Path(f).parts or f.startswith(PATCH_REFUSED)]
        if bad:
            raise Blocked(f"lineage {n}'s boundary patch {rel} touches {bad}: a boundary patch changes frozen code, "
                          f"never {', '.join(PATCH_REFUSED)}")
        what = patch_summary(text) or ", ".join(files)
        out: dict = {}

        def check(repo: Path, pf: Path) -> str:
            fwd = self.w.git(repo, "apply", "--check", str(pf), mutating=False)
            if fwd.returncode == 0:
                return "apply"
            if self.w.git(repo, "apply", "--check", "--reverse", str(pf), mutating=False).returncode == 0:
                return "already applied"
            raise Blocked(f"lineage {n}'s boundary patch {rel} ({what}) does not apply to origin/main: "
                          f"{(fwd.stderr or fwd.stdout).strip()[-400:]}; fix the patch on main (the boundary retries "
                          f"hourly); lineage {n} is not frozen without it")

        def mutate(repo):
            if repo is None:   # dry run: the check only, against the scratch (or live) checkout's working tree
                r = self.scratch_repo()
                pf = r / rel
                out["result"] = check(r, pf) if pf.is_file() else "unchecked (no patch file in the checkout)"
                self.say(f"  WOULD apply {rel} ({', '.join(files)}): git apply --check -> {out['result']}")
                return files
            out["result"] = check(repo, repo / rel)
            if out["result"] != "apply":
                return []
            r = self.w.git(repo, "apply", str(repo / rel))
            if r.returncode:
                raise Blocked(f"git apply {rel} failed after its check passed: {(r.stderr or r.stdout).strip()[-400:]}")
            out["result"] = "applied"
            return files

        sha = self.commit_push(f"lineage {n} boundary patch ({what})", mutate)
        result = out.get("result", "?")
        if self.w.dry:
            return
        b["boundary_patch"] = {"file": rel, "files": files, "result": result, "commit": sha,
                               "patch_sha256": hashlib.sha256(text.encode()).hexdigest()[:16], "at": iso(self.w.now())}
        summary = (f"boundary patch {rel} ({what}) {result} on origin/main at the {m} -> {n} boundary"
                   + (f" (commit {sha})" if sha else "") + f", files {', '.join(files)}: after lineage {m} ended and "
                   f"before lineage {n}'s exam, pull and freeze, so lineage {n}'s digest is the first with it")
        row = {"schemaVersion": 1, "ts": iso(self.w.now()), "side": "teacher", "actor": "lineages",
               "kind": "change-applied", "subject": "boundary-patch", "generation": 0, "summary": summary}
        self.w.append(run_dir(n) / "change-ledger.jsonl", json.dumps(row) + "\n")
        self.event(m, {"event": "note", "side": "teacher", "actor": "lineages", "summary": summary})
        self.did(f"boundary {m} -> {n}: {summary}", f"the boundary {m} -> {n}")

    def exam_final(self, n: int, exam_n: dict | None, b: dict) -> str | None:
        """D104: is lineage n's exam already built (why, or None)? Its exam-building steps (graduation, era-2 rotation and
        trim, the pool join, D90, the carry) ran to the end at this boundary (`exam_final` in lineage m's driver.json
        boundary block), or the Vault already drew lineage n (its first-time split rewrote first_time: tasks = the dev
        list, the held-out tasks git-removed): recomputing would read the split exam as an unbuilt one (the ready pool's
        held-out tasks "join" again, the carry and D90 change). A generated exam copies lineage m's drawn block, so the
        draw counts only by lineage n's own Vault files."""
        if exam_n is None:
            return None
        if b.get("exam_final"):
            return f"built at this boundary at {b['exam_final'].get('at', '?')}"
        # L14 (council/overseer, Felipe launch order Dec 8): a non-sealed draw (stage.nonsealed_draw --execute) keeps the
        # previous lineage's first-time reference, so nothing above recognizes it. driver/EXAM-FINAL-lineage-n.sha256
        # pins the drawn file's sha256: equal on origin/main -> final (never graduated, rewritten or carried); differ ->
        # BLOCKED before any exam step.
        pin = DRIVER_DIR / f"EXAM-FINAL-lineage-{n}.sha256"
        if pin.exists():
            want = (pin.read_text().split() or [""])[0].strip().lower()
            txt = self.show_main(f"pack/exams/lineage-{n}.json")
            got = hashlib.sha256(txt.encode()).hexdigest() if txt is not None else None
            if len(want) != 64 or got != want:
                self.block(n, f"lineage {n}'s exam on origin/main ({got}) is not the pinned drawn exam ({want or '?'}, "
                              f"{pin}): refusing every exam step")
            return f"the pinned drawn exam (sha256 {want[:16]}, {pin.name})"
        ft = exam_n.get("first_time") or {}
        if str(ft.get("heldout_tokens_file") or "").endswith(f"lineage-{n}.ft-tokens.json") and ft.get("split_draw"):
            return f"the Vault's first-time draw of lineage {n} is in it (first_time.split_draw)"
        for f in (f"vault/digests/lineage-{n}.ft.json", f"vault/digests/lineage-{n}.json"):
            if self.show_main(f) is not None:
                return f"the Vault already drew lineage {n} ({f} on origin/main)"
        return None

    def graduate(self, m: int, n: int, exam_m: dict, exam_n: dict, b: dict) -> dict:
        """D44 graduation at the m -> n boundary: lineage m's first-time-dev tasks (and its held-out ones scored at m's
        final) join lineage n's known set (`graduated`, fresh (task, seed) offsets), with their packages in tasks/;
        never-scored held-out tasks are carried (the Vault hands their packages over) and stay first-time. Lineage n
        takes the whole ready pool (D52); with fewer than 4 first-time tasks (pool + carried + m's carry-over) it
        starts at once without a first-time block and they carry over to lineage n+1 (no holds, ever). Lineages 1-2:
        nothing."""
        rm = run_dir(m)
        if b.get("ft_fallback"):   # D50 already lapsed and committed lineage n's exam (origin/main is the record)
            return exam_n
        prior = dict(sorted(((exam_m.get("first_time_carry") or {}).get("tasks") or {}).items()))
        prior_sealed = (exam_m.get("first_time_carry") or {}).get("sealed_carry")   # D72: still in the Vault
        grad = graduation_plan(m, exam_m, rm)
        if grad is None:
            if not prior and not prior_sealed:
                if n < FT_POOL_FROM_LINEAGE:
                    return exam_n
                return self.ft_enough(m, n, dict(exam_n), carried={}, b=b)   # D52: the ready pool alone
            # D50: lineage m ran without a first-time block; its carried-over tasks join lineage n's batch
            merged = dict(exam_n)
            if merged.get("first_time_carry") == exam_m.get("first_time_carry"):
                merged.pop("first_time_carry", None)
            if ft_drawn(merged):
                merged.pop("first_time", None)
            own = merged.get("first_time") or {}
            merged["first_time"] = {**own, "tasks": {**prior, **(own.get("tasks") or {})},
                                    **({"sealed_carry": prior_sealed} if prior_sealed else {})}
            if "draw" not in merged["first_time"] and (exam_m.get("first_time_carry") or {}).get("draw"):
                merged["first_time"]["draw"] = exam_m["first_time_carry"]["draw"]
            if not b.get("carry_over") and merged != exam_n:
                k = int((prior_sealed or {}).get("tasks") or 0)
                self.commit_push(f"lineage {n} exam: {len(prior) + k} first-time task(s) carried over from lineage {m}, "
                                 f"which ran without a first-time block, join lineage {n}'s batch (D50"
                                 + (f"; {k} of them still sealed in the Vault, D72)" if k else ")"),
                                 lambda repo: self.write_json_file(repo, f"pack/exams/lineage-{n}.json", merged))
                b["carry_over"] = {"tasks": sorted(prior), **({"sealed": k} if k else {}), "at": iso(self.w.now())}
            return self.ft_enough(m, n, merged, carried=prior, b=b)
        stage = DRIVER_DIR / f"carry-lineage-{m}"
        carried: dict[str, dict] = {}
        sealed = 0
        if grad["carry"] and not b.get("carry") and not b.get("ft_sealed"):
            # D72: decided once, before anything leaves the Vault. With the exam's 3-task fallback applying (pool +
            # m's carried + carry-over = exactly 3) and `sealed_carried: "heldout"`, lineage m's never-scored held-out
            # tasks stay sealed: no ft-carry, no package in the repo; the freeze's Vault draw holds them out first.
            base = merge_graduation(exam_n, grad, {}, exam_m)
            known = set(((base.get("first_time") or {}).get("tasks") or {})) | set(prior)
            n_ft = len(known | set(self.ready_pool(n, base))) + int(grad["heldout"])
            fb = ft_fallback(n, ft_draw_cfg(exam_n, exam_m), n_ft, int(grad["heldout"]))
            if fb and fb.get("sealed_carried") == "heldout":
                b["ft_sealed"] = {"from_lineage": m, "tasks": int(grad["heldout"]), "n_ft": n_ft, "at": iso(self.w.now())}
        if grad["carry"] and b.get("ft_sealed"):
            sealed = int(b["ft_sealed"]["tasks"])
        elif grad["carry"]:
            if not b.get("carry"):
                for f in (f"vault/digests/lineage-{m}.ft.json", f"vault/digests/lineage-{m}.log.jsonl"):
                    txt = self.show_main(f)
                    if txt is not None:
                        self.w.write(stage / "digests" / Path(f).name, txt)
                b["carry"] = {"tids": self.w.vault_ft_carry(m, stage), "at": iso(self.w.now())}
            for tid in b["carry"]["tids"]:
                tj = jload(stage / "tasks" / tid / "task.json", {}) or {}
                if tj:
                    carried[tid] = _task_spec(tj)
        merged = merge_graduation(exam_n, grad, carried, exam_m)
        if sealed:   # D72: counts only; lineage m's settings (draw) unless lineage n's exam has its own
            own = {k: v for k, v in (merged.get("first_time") or {}).items() if k not in FT_DRAWN_KEYS}
            ftm = exam_m.get("first_time") or {}
            merged["first_time"] = {"dev_on_reps": ftm.get("dev_on_reps", [0]),
                                    **({"draw": ftm["draw"]} if ftm.get("draw") else {}), **own,
                                    "tasks": own.get("tasks") or {}, "sealed_carry": {"lineage": m, "tasks": sealed}}
        if prior:   # a lineage that both drew and carried over cannot happen (D50 pops the block); kept for safety
            own = merged.get("first_time") or {}
            merged["first_time"] = {**own, "tasks": {**prior, **(own.get("tasks") or {})}}
        if _famod().era2(exam_n):   # D99: the known cap per family, newest in, oldest out to the reserve
            merged = self.era2_rotate(m, n, exam_m, exam_n, merged, grad, b)
            merged = self.era2_trim(m, n, exam_n, merged, b)   # and each family's first-time set at its target
        merged = self.d90_repair(m, n, exam_m, merged, grad, b)   # D90 (lineage 8+): train cells only
        if not b.get("graduation"):
            def mutate(repo):
                paths = [f"pack/exams/lineage-{n}.json"]
                if repo is None:
                    self.say(f"  WOULD graduate {sorted(grad['graduated']['tasks'])} into lineage {n}'s known set; carry "
                             f"{sorted(carried)}" + (f" and keep {sealed} sealed in the Vault (D72)" if sealed else "")
                             + f"; copy released packages {sorted(grad['released'])} into tasks/")
                    return paths
                (repo / paths[0]).write_text(json.dumps(merged, indent=1) + "\n")
                for tid, src in list(grad["released"].items()) + [(t, str(stage / "tasks" / t)) for t in carried]:
                    dst = repo / "tasks" / tid
                    if dst.exists():
                        shutil.rmtree(dst)
                    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
                    for root, dirs, files in os.walk(dst):
                        os.chmod(root, 0o755)
                        for f in files:
                            os.chmod(os.path.join(root, f), 0o644)
                    paths.append(f"tasks/{tid}")
                for f in (stage / "digests").glob("*") if carried else []:
                    (repo / "vault" / "digests").mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, repo / "vault" / "digests" / f.name)
                    paths.append(f"vault/digests/{f.name}")
                return paths
            self.commit_push(f"lineage {n} exam: lineage {m}'s first-time tasks graduate ({len(grad['graduated']['tasks'])} "
                             f"known task(s) with fresh (task, seed) offsets); "
                             + (f"{sealed} never-scored held-out task(s) carried sealed: they stay in the Vault and "
                                f"are held out first at the freeze (D72 3-task fallback)" if sealed else
                                f"{len(carried)} never-scored held-out task(s) carried as first-time (D44)")
                             + (f"; D90: {len(b['d90']['repairs'])} train slot(s) repaired"
                                if (b.get("d90") or {}).get("repairs") else ""), mutate)
            b["graduation"] = {"graduated": sorted(grad["graduated"]["tasks"]), "released": sorted(grad["released"]),
                               "carried": sorted(carried), **({"sealed": sealed} if sealed else {}),
                               "at": iso(self.w.now())}
        return self.ft_enough(m, n, merged, carried={**prior, **carried}, b=b)

    def ready_pool(self, n: int, exam_n: dict) -> dict[str, dict]:
        """D52: the ready pool on origin/main: every tasks/<TID>/task.json with `"pool": "ready"` (the task worker sets
        it when a task passed every check against the lab lineage n will see) that no exam up to lineage n names yet
        (first_time, graduated, first_time_carry). D124: never a task an exam up to lineage n keeps out (exam_kept_out:
        era2.withdrawn, era2.reserve out at or before n): lineage 9's held-out T915, released by the final into tasks/
        with pool "ready" and withdrawn to the reserve by the graduation's cuts, re-joined lineage 10 here (86f837c9)."""
        r = self.w.git(self.scratch_repo(), "ls-tree", "--name-only", "origin/main", "tasks/", mutating=False)
        if r.returncode:
            return {}
        used: set[str] = set()
        kept: dict[str, str] = {}
        for k in range(1, n):
            ek = json.loads(self.show_main(f"pack/exams/lineage-{k}.json") or "{}")
            used |= exam_task_ids(ek)
            kept.update(exam_kept_out(ek, n))
        used |= exam_task_ids(exam_n)
        kept.update(exam_kept_out(exam_n, n))
        out: dict[str, dict] = {}
        self.pool_kept_out: dict[str, str] = {}   # D124: ready tasks an exam keeps out (never joined)
        self.pool_refused: dict[str, str] = {}
        self.pool_rooms: dict[str, str] = {}
        self.pool_later: dict[str, int] = {}   # D88 addendum: ready tasks authored for a later lineage (not joined)
        try:
            ledger = json.loads(self.show_main("tasks/diversity-ledger.json") or "{}")
        except ValueError:
            ledger = {}
        for path in r.stdout.split():
            tid = path.rstrip("/").split("/")[-1]
            if not FT_TID.match(tid) or tid in used:
                continue
            try:
                tj = json.loads(self.show_main(f"tasks/{tid}/task.json") or "")
            except ValueError:
                continue
            if isinstance(tj, dict) and tj.get("pool") == "ready":
                if tid in kept:   # D124: withdrawn or in the reserve: only an exam's own hand-listing brings it back
                    self.pool_kept_out[tid] = kept[tid]
                    continue
                af = task_authored_for(tj, ledger if isinstance(ledger, dict) else {})
                if n >= D88_FROM_LINEAGE and af is not None and af > n:   # D88 addendum: a later lineage's task
                    self.pool_later[tid] = af
                    continue
                ok, why = d83_admits(tj, ledger if isinstance(ledger, dict) else {})
                if not ok:   # D83: refused at the join; it stays `ready` in the pool for a later boundary
                    self.pool_refused[tid] = why
                    continue
                try:
                    out[tid] = _task_spec(tj)
                except (KeyError, TypeError):
                    continue
                self.pool_rooms[tid] = d88_room(tj)
        return dict(sorted(out.items()))

    def d88_cap(self, m: int, n: int, merged: dict, pool: dict, b: dict) -> dict:
        """D88: lineage n >= 7 joins at most D88_CAP first-time tasks; over it, a room-balanced subset of the ready pool
        (d88_select). Logged once per boundary (driver.log, lineage m's ledger, an event, driver/pool-deferred.json)."""
        if n < D88_FROM_LINEAGE or not pool:
            return pool
        own = merged.get("first_time") or {}
        sc = own.get("sealed_carry") if isinstance(own.get("sealed_carry"), dict) else None
        fixed = len(own.get("tasks") or {}) + int((sc or {}).get("tasks") or 0)
        left = max(0, D88_CAP - fixed)
        if len(pool) <= left:
            return pool
        rooms = {t: (getattr(self, "pool_rooms", {}) or {}).get(t, "?") for t in pool}
        joined, deferred = d88_select(rooms, {}, left)
        summary = (f"D88: lineage {n}'s ready pool has {len(pool)} tasks for {left} places (cap {D88_CAP}, {fixed} "
                   f"already in the batch): a room-balanced subset joins (<= {D88_PER_ROOM} per room, seed {D88_SEED}): "
                   f"{joined}; deferred to a later boundary (they stay ready): {deferred}")
        if b.get("d88") != {"joined": joined, "deferred": deferred}:
            self.say(summary)
            t = iso(self.w.now())
            self.w.append(DRIVER_DIR / "driver.log", f"{t} {summary}\n")
            self.w.write(DRIVER_DIR / "pool-deferred.json", json.dumps(
                {"boundary": f"{m} -> {n}", "at": t, "rule": "D88", "seed": D88_SEED, "joined": joined,
                 "deferred": deferred, "rooms": rooms}, indent=1) + "\n")
            self.w.append(run_dir(m) / "change-ledger.jsonl", json.dumps(
                {"schemaVersion": 1, "ts": t, "side": "teacher", "actor": "lineages", "kind": "note",
                 "subject": "first-time", "summary": summary}) + "\n")
            self.event(m, {"event": "note", "side": "teacher", "actor": "lineages", "summary": summary})
            b["d88"] = {"joined": joined, "deferred": deferred}
        return {t: pool[t] for t in joined}

    def era2_rotate(self, m: int, n: int, exam_m: dict, exam_n: dict, merged: dict, grad: dict | None, b: dict) -> dict:
        """D99: lineage n's known set (an era-2 exam) capped per family (scripts/era2.py rotate_graduation: exam n's own
        graduated tasks stay, then this boundary's graduating first-time tasks, then the newest; the rest join
        era2.reserve). Logged once per boundary and result: driver.log, lineage m's ledger, an event."""
        out, info = _e2mod().rotate_graduation(exam_m, exam_n, merged, grad, n)
        key = {"kept": info["kept"], "retired": info["retired"]}
        if b.get("era2_rotation") != key:
            summary = (f"D99 at the {m} -> {n} boundary: the known set capped at {info['cap']} per family (the base task "
                       f"counts in its family): {len(info['kept'])} graduated task(s) kept; {len(info['retired'])} "
                       f"rotated out to the reserve (era2.reserve){': ' + ', '.join(info['retired']) if info['retired'] else ''}")
            self.say(summary)
            t = iso(self.w.now())
            self.w.append(DRIVER_DIR / "driver.log", f"{t} {summary}\n")
            self.w.append(run_dir(m) / "change-ledger.jsonl", json.dumps(
                {"schemaVersion": 1, "ts": t, "side": "teacher", "actor": "lineages", "kind": "note",
                 "subject": "era2-rotation", "summary": summary}) + "\n")
            self.event(m, {"event": "note", "side": "teacher", "actor": "lineages", "summary": summary})
            b["era2_rotation"] = key
        return out

    def era2_trim(self, m: int, n: int, exam_n: dict, merged: dict, b: dict) -> dict:
        """D99: each family's first-time set at most its target (scripts/era2.py trim_first_time); the excess (e.g.
        lineage m's carried never-scored held-out tasks) waits unseen in first_time_carry. Logged once per result."""
        out, info = _e2mod().trim_first_time(exam_n, merged, n)
        if info["carry"] and b.get("era2_trim") != info["carry"]:
            summary = (f"D99 at the {m} -> {n} boundary: each family's first-time set capped at its target; "
                       f"{len(info['carry'])} unseen task(s) wait in first_time_carry for a later lineage: "
                       f"{', '.join(info['carry'])}")
            self.say(summary)
            t = iso(self.w.now())
            self.w.append(DRIVER_DIR / "driver.log", f"{t} {summary}\n")
            self.w.append(run_dir(m) / "change-ledger.jsonl", json.dumps(
                {"schemaVersion": 1, "ts": t, "side": "teacher", "actor": "lineages", "kind": "note",
                 "subject": "first-time", "summary": summary}) + "\n")
            self.event(m, {"event": "note", "side": "teacher", "actor": "lineages", "summary": summary})
            b["era2_trim"] = info["carry"]
        return out

    def era2_pool(self, m: int, n: int, merged: dict, pool: dict, b: dict) -> dict:
        """D99: the ready pool's family-balanced join into an era-2 exam (scripts/era2.py pool_join: each family up to its
        first-time target, D88's room-balanced selection and per-room cap across families; D88's total cap does not
        apply). Logged once per boundary and result."""
        joined, info = _e2mod().pool_join(pool, getattr(self, "pool_rooms", {}) or {}, merged, d88_select)
        key = {f: v["joined"] for f, v in info.items()}
        if b.get("era2_pool") != key:
            summary = (f"D99 at the {m} -> {n} boundary: the ready pool joins by family (up to each family's first-time "
                       f"target, <= {D88_PER_ROOM} per room): " + "; ".join(
                           f"family {f}: {len(v['joined'])} of {v['need']} needed ({v['left']} left ready)"
                           for f, v in info.items()))
            self.say(summary)
            t = iso(self.w.now())
            self.w.append(DRIVER_DIR / "driver.log", f"{t} {summary}\n")
            self.w.append(run_dir(m) / "change-ledger.jsonl", json.dumps(
                {"schemaVersion": 1, "ts": t, "side": "teacher", "actor": "lineages", "kind": "note",
                 "subject": "first-time", "summary": summary}) + "\n")
            self.event(m, {"event": "note", "side": "teacher", "actor": "lineages", "summary": summary})
            b["era2_pool"] = key
        return joined

    def d90_repair(self, m: int, n: int, exam_m: dict, merged: dict, grad: dict, b: dict) -> dict:
        """D90: lineage n >= 8's train block without the train cells unreachable by construction (scripts/trainrepair.py:
        lineage m's dead train cells by their records in lineages m-1..m, and lineage n's jam train seeds the offline pose
        screen predicts dead), each slot re-drawn (graduated.tasks[TID].train_repair) or dropped after 5 draws. Train
        cells only: dev, guard, held-out and first-time cells are never read or changed. Logged once per boundary (and
        result): driver.log, lineage m's ledger, an event, driver/train-repair-lineage-<n>.json. Fails open: an error is
        logged and lineage n's exam keeps its unrepaired train block."""
        if n < D90_FROM_LINEAGE:
            return merged
        TR = _trmod()
        released = (grad or {}).get("released") or {}

        def load_task(tid: str) -> dict | None:
            if tid in released:
                return jload(Path(released[tid]) / "task.json")
            txt = self.show_main(f"tasks/{tid}/task.json")
            return json.loads(txt) if txt else None

        t = iso(self.w.now())
        try:
            prior = TR.prior_repair_seeds([json.loads(self.show_main(f"pack/exams/lineage-{k}.json") or "{}")
                                           for k in range(D90_FROM_LINEAGE, n)])
            p = TR.plan(m, n, exam_m, merged, load_task, RUNS, prior)
        except Exception as e:  # noqa: BLE001 - D90 never stops a boundary; the error is on the record
            summary = f"D90 at the {m} -> {n} boundary FAILED ({type(e).__name__}: {e}); lineage {n}'s train block is unrepaired"
            if b.get("d90") != {"error": str(e)}:
                self.say(summary)
                self.w.append(DRIVER_DIR / "driver.log", f"{t} {summary}\n")
                self.w.append(run_dir(m) / "change-ledger.jsonl", json.dumps(
                    {"schemaVersion": 1, "ts": t, "side": "teacher", "actor": "lineages", "kind": "note",
                     "subject": "train-repair", "summary": summary}) + "\n")
                self.event(m, {"event": "note", "side": "teacher", "actor": "lineages", "summary": summary})
                b["d90"] = {"error": str(e)}
            return merged
        key = {"dead": [TR.cell_key(c) for c in p["dead"]],
               "repairs": [[r["tid"], r["condition"], r["profile"], r["rep"], r["was"], r["seed"]] for r in p["repairs"]]}
        if b.get("d90") != key:
            summary = TR.summary(p)
            self.say(summary)
            self.w.append(DRIVER_DIR / "driver.log", f"{t} {summary}\n")
            self.w.write(DRIVER_DIR / f"train-repair-lineage-{n}.json", json.dumps(
                {"boundary": f"{m} -> {n}", "at": t, **{k: v for k, v in p.items() if k not in ("exam", "verdicts")},
                 "thresholds": {"reasons": list(TR.D90_REASONS), "min_episodes": TR.D90_MIN_EPISODES,
                                "min_libraries": TR.D90_MIN_LIBRARIES, "max_draws": TR.D90_MAX_DRAWS,
                                "short_mm": TR.D90_SHORT_MM, "past_mm": TR.D90_PAST_MM}}, indent=1) + "\n")
            self.w.append(run_dir(m) / "change-ledger.jsonl", json.dumps(
                {"schemaVersion": 1, "ts": t, "side": "teacher", "actor": "lineages", "kind": "note",
                 "subject": "train-repair", "summary": summary}) + "\n")
            self.event(m, {"event": "note", "side": "teacher", "actor": "lineages", "summary": summary})
            b["d90"] = key
        return p["exam"]

    def log_pool_refused(self, m: int, n: int, b: dict) -> None:
        """D83: the ready tasks the join refused (authored for lineage >= 6 without a passing reference record), once per
        boundary and set: driver.log, LAST.md (driver/pool-refused.json), lineage m's ledger and an event. They stay in
        the pool (task.json unchanged). Never fatal."""
        refused = dict(sorted((getattr(self, "pool_refused", None) or {}).items()))
        try:
            if not refused:
                if not self.w.dry and (DRIVER_DIR / "pool-refused.json").exists():
                    self.w.remove(DRIVER_DIR / "pool-refused.json")
                return
            if b.get("pool_refused") == refused:
                return
            summary = (f"the {m} -> {n} boundary's ready-pool join refused {len(refused)} task(s) authored for lineage "
                       f">= {D83_FROM_LINEAGE} without a passing D83 reference record (they stay in the pool): "
                       + "; ".join(f"{t}: {w}" for t, w in refused.items()))
            self.say(summary)
            t = iso(self.w.now())
            self.w.append(DRIVER_DIR / "driver.log", f"{t} D83 pool join refused: {summary}\n")
            self.w.write(DRIVER_DIR / "pool-refused.json",
                         json.dumps({"boundary": f"{m} -> {n}", "at": t, "tasks": refused}, indent=1) + "\n")
            rm = run_dir(m)
            row = {"schemaVersion": 1, "ts": t, "side": "teacher", "actor": "lineages", "kind": "note",
                   "subject": "first-time", "summary": summary}
            self.w.append(rm / "change-ledger.jsonl", json.dumps(row) + "\n")
            self.event(m, {"event": "note", "side": "teacher", "actor": "lineages", "summary": summary})
            b["pool_refused"] = refused
        except Exception as e:  # noqa: BLE001 - logging only; the refusal itself already happened
            self.say(f"pool refusal log failed: {type(e).__name__}: {e}")

    def ft_enough(self, m: int, n: int, merged: dict, *, carried: dict, b: dict) -> dict:
        """D52 (Felipe, Nov 18: no holds, ever): the boundary takes the whole ready pool into lineage n's first-time
        batch (committed to origin/main for the freeze) and never waits. With >= 4 first-time tasks (pool + carried +
        any hand-listed) the Vault draws as usual (D44). With fewer, lineage n starts at once without a first_time block;
        its tasks (the carried ones still sealed from every model, the pool ones never shown to Jane) move to
        `first_time_carry` and join lineage n+1's batch. Logged in lineage m's ledger, as an event and in LAST.md."""
        pool = self.ready_pool(n, merged)
        self.log_pool_refused(m, n, b)
        later = dict(sorted((getattr(self, "pool_later", None) or {}).items()))
        if later and b.get("pool_later") != later:   # D88 addendum: logged once per boundary and set
            self.say(f"the {m} -> {n} boundary leaves {len(later)} ready task(s) authored for a later lineage in the "
                     f"pool: {later}")
            b["pool_later"] = later
        kept_out = dict(sorted((getattr(self, "pool_kept_out", None) or {}).items()))
        if kept_out and b.get("pool_kept_out") != kept_out:   # D124: logged once per boundary and set
            self.say(f"the {m} -> {n} boundary's ready-pool join leaves out {len(kept_out)} ready task(s) an exam keeps "
                     f"out (D124): {kept_out}")
            b["pool_kept_out"] = kept_out
        pool = self.era2_pool(m, n, merged, pool, b) if _famod().era2(merged) else self.d88_cap(m, n, merged, pool, b)
        pool = {t: s for t, s in pool.items() if t not in exam_kept_out(merged, n)}   # D124: the join never re-admits
        if pool:
            own = merged.get("first_time") or {}
            merged = {**merged, "first_time": {**own, "tasks": {**pool, **(own.get("tasks") or {})}}}
            if not b.get("pool"):
                self.commit_push(f"lineage {n} exam: the ready pool's {len(pool)} first-time task(s) {sorted(pool)} join "
                                 f"its batch (D52)",
                                 lambda repo: self.write_json_file(repo, f"pack/exams/lineage-{n}.json", merged))
                b["pool"] = {"tasks": sorted(pool), "at": iso(self.w.now())}
        merged, gone = drop_kept_out(merged, n)   # D124: a carried (D50, D44) or listed task an exam keeps out never stays
        if gone and b.get("kept_out_drop") != sorted(gone):
            self.say(f"lineage {n} exam: {len(gone)} first-time task(s) an exam keeps out leave the batch (D124): {gone}")
            self.commit_push(f"lineage {n} exam: {len(gone)} first-time task(s) an exam keeps out leave the batch (D124: "
                             f"era2.withdrawn / era2.reserve): {sorted(gone)}",
                             lambda repo: self.write_json_file(repo, f"pack/exams/lineage-{n}.json", merged))
            b["kept_out_drop"] = sorted(gone)
        ftb = merged.get("first_time") or {}
        tasks = ftb.get("tasks") or {}
        sc = ftb.get("sealed_carry") if isinstance(ftb.get("sealed_carry"), dict) else None
        n_sealed = int((sc or {}).get("tasks") or 0)
        n_ft = len(tasks) + n_sealed
        fb = ft_fallback(n, ftb.get("draw") or {}, n_ft, n_sealed)
        rm = run_dir(m)
        n_car = len([t for t in tasks if t in carried]) + n_sealed
        have = f"{n_ft} first-time task(s) ({n_ft - n_car} fresh, {n_car} carried" + (
            f", {n_sealed} of them sealed)" if n_sealed else ")")
        if n_ft >= FT_MIN_TASKS:
            return merged
        if fb:   # D72: exactly 3 (the exam's fallback): a first-time block anyway, the held-out side kept sealed
            sealed_first = fb.get("sealed_carried") == "heldout"
            doc = (f"D72 {n_ft}-task fallback (pre-registered before the boundary): {have} at the {m} -> {n} boundary, "
                   f"one short of {FT_MIN_TASKS}. " + (
                       f"The {n_sealed} carried sealed task(s) never left the Vault (not named here, not in tasks/) and "
                       f"are held out first; " if n_sealed and sealed_first else "")
                   + f"the Vault's seed draws the rest of the held-out side (min_heldout 2) and the other task(s) go "
                   f"to dev (at least {fb['min_dev']}). Same plan formulas; with so few dev tasks SE_F, tol_F and the MDE "
                   f"are wider (plan.fallback, plan.note): F dev rests on the dev task(s) alone, so a claim that a "
                   f"change generalizes to new tasks needs the first-time-held-out result at the final.")
            merged = {**merged, "first_time": {**ftb, "_doc": doc}}
            if not b.get("ft_fallback3"):
                self.commit_push(f"lineage {n} exam: the D72 {n_ft}-task first-time fallback ({have}); the held-out side "
                                 f"stays sealed, the plan (wider tolerance and MDE) is fixed at the freeze",
                                 lambda repo: self.write_json_file(repo, f"pack/exams/lineage-{n}.json", merged))
                b["ft_fallback3"] = {"n": n_ft, "sealed": n_sealed, "dev_candidates": sorted(tasks), "at": iso(self.w.now())}
                summary = (f"lineage {n} runs a {n_ft}-task first-time block (D72 fallback, below the usual "
                           f"{FT_MIN_TASKS}): {have}; the held-out side stays sealed, the rest go to dev; the freeze "
                           f"records the wider plan (F dev rests on fewer tasks)")
                row = {"schemaVersion": 1, "ts": iso(self.w.now()), "side": "teacher", "actor": "lineages",
                       "kind": "note", "subject": "first-time", "summary": summary}
                self.w.append(rm / "change-ledger.jsonl", json.dumps(row) + "\n")
                self.w.append(rm / "NOTES.md", f"- {row['ts']} — [teacher/lineages] note: {summary}\n")
                self.event(m, {"event": "note", "side": "teacher", "actor": "lineages", "summary": summary})
                self.did(f"boundary {m} -> {n}: lineage {n} with the D72 {n_ft}-task first-time fallback ({have})",
                         f"the boundary {m} -> {n}")
            return merged
        out = dict(merged)
        out.pop("first_time", None)
        if tasks or n_sealed:
            out["first_time_carry"] = {"tasks": dict(sorted(tasks.items())), "since_lineage": n,
                                       "why": f"{have} < {FT_MIN_TASKS} at the boundary (D52: no holds)",
                                       **({"sealed_carry": sc} if n_sealed else {}),
                                       **({"draw": ftb["draw"]} if ftb.get("draw") else {})}
        if not b.get("ft_fallback"):
            self.commit_push(f"lineage {n} exam: no first-time block ({have} < {FT_MIN_TASKS} at the boundary); "
                             f"{'they carry over to lineage ' + str(n + 1) if tasks or n_sealed else 'nothing to carry'} "
                             "(D52, no holds)",
                             lambda repo: self.write_json_file(repo, f"pack/exams/lineage-{n}.json", out))
            b["ft_fallback"] = {"tasks": sorted(tasks), "at": iso(self.w.now())}
            summary = (f"lineage {n} starts without a first-time block: {have} < {FT_MIN_TASKS} at the boundary, and "
                       f"boundaries never wait (D52)" + (f"; {sorted(tasks)} carry over to lineage {n + 1}'s batch, "
                                                         "still unseen by Jane" if tasks else "")
                       + (f"; {n_sealed} carried task(s) stay sealed in the Vault for lineage {n + 1} (D72)"
                          if n_sealed else ""))
            row = {"schemaVersion": 1, "ts": iso(self.w.now()), "side": "teacher", "actor": "lineages", "kind": "note",
                   "subject": "first-time", "summary": summary}
            self.w.append(rm / "change-ledger.jsonl", json.dumps(row) + "\n")
            self.w.append(rm / "NOTES.md", f"- {row['ts']} — [teacher/lineages] note: {summary}\n")
            self.event(m, {"event": "note", "side": "teacher", "actor": "lineages", "summary": summary})
            self.did(f"boundary {m} -> {n}: lineage {n} without a first-time block ({have})", f"the boundary {m} -> {n}")
        return out

    def exam_for_seed(self, m: int, n: int) -> dict:
        """Lineage n's exam as the freeze will see it: the hand-written one on origin/main, else lineage m's (the
        generated exam copies its keys)."""
        txt = (self.show_main(f"pack/exams/lineage-{n}.json") or self.show_main(f"pack/exams/lineage-{m}.json")
               or self.show_main("pack/exam.json"))
        try:
            e = json.loads(txt) if txt else {}
        except ValueError:
            e = {}
        return e if isinstance(e, dict) else {}

    def read_override(self, n: int, exam_n: dict) -> dict | None:
        """driver/seed-override-lineage-n.json, checked: None when absent; else {file, file_sha256, use, reasons, doc}.
        It is used only when lineage n's exam carries `requires_exam_key`, the library dir's sha is `library_sha`
        (files_sha, 8+ characters), and for `night.library` the library is a built Rust library (manifest, gates) and
        the harness patch carries the Rust crystallizer skill."""
        p = override_path(n)
        if not p.exists():
            return None
        raw = p.read_bytes()
        out = {"file": str(p), "file_sha256": hashlib.sha256(raw).hexdigest()[:16], "use": False, "reasons": [],
               "doc": {}}
        why = out["reasons"]
        try:
            doc = json.loads(raw)
        except ValueError as e:
            why.append(f"not valid JSON ({e})")
            return out
        if not isinstance(doc, dict):
            why.append("not a JSON object")
            return out
        out["doc"] = doc
        miss, extra = sorted(OVERRIDE_REQUIRED - set(doc)), sorted(set(doc) - OVERRIDE_FIELDS)
        if miss:
            why.append(f"missing field(s) {', '.join(miss)}")
        if extra:
            why.append(f"unknown field(s) {', '.join(extra)}")
        key = doc.get("requires_exam_key")
        if not isinstance(key, str) or not key:
            why.append("no requires_exam_key")
        elif not exam_has(exam_n, key):
            why.append(f"lineage {n}'s exam does not carry `{key}`")
        lib = Path(str(doc.get("library") or ""))
        want = str(doc.get("library_sha") or "").lower()
        if not doc.get("library") or not lib.is_absolute() or not lib.is_dir():
            why.append(f"library dir `{doc.get('library')}` is not an existing absolute dir")
        else:
            got = files_sha_full(lib)
            if len(want) < 8 or not got.startswith(want):
                why.append(f"library sha mismatch: `{lib}` is `{got[:8]}`, the override says `{want or '-'}`")
            if key == RUST_KEY:
                prob = rust_library_problem(lib)
                if prob:
                    why.append(f"library `{lib}` is not a checked Rust library: {prob}")
        patch = doc.get("harness_patch") or {}
        if not isinstance(patch, dict):
            why.append("harness_patch is not an object")
            patch = {}
        for rel, src in sorted(patch.items()):
            if rel not in HARNESS_FILES and rel not in OPTIONAL_HARNESS_FILES:
                why.append(f"harness_patch names `{rel}`, not a harness file")
            elif not isinstance(src, str) or not Path(src).is_absolute() or not Path(src).is_file() \
                    or not Path(src).read_text(errors="replace").strip():
                why.append(f"harness_patch `{rel}`: `{src}` is not a non-empty file (absolute path)")
        if key == RUST_KEY:
            sk = patch.get("skills/crystallizer/SKILL.md")
            if not (isinstance(sk, str) and Path(sk).is_file() and is_rust_skill(Path(sk).read_text(errors="replace"))):
                why.append("harness_patch carries no Rust crystallizer skill (skills/crystallizer/SKILL.md with front "
                           "matter `library: rust`)")
        out["use"] = not why
        return out

    def touch_graft(self, m: int, n: int, pick: Path, exam_n: dict) -> dict:
        """D99 note 4: lineage n's exam is era >= 2, so its Rust seed library must carry the touch wire. A library that
        already carries it is used as is. Otherwise scripts/jltouch.py grafts it (the wire patch, bridge.py's route,
        the night's code gate) into libs/jl-touch-<base sha8>; a graft already there for the same base (gate passed,
        sha unchanged) is reused. FAIL CLOSED: no graft, no Era-2 freeze: the boundary is Blocked with the reason
        (driver.log, LAST.md BLOCKED, a seed-blocked event) and retried hourly. The box check and the behaviour
        identity (jltouch.py verify, on one of our boxes) cannot run here: until the graft's manifest says ok, LAST.md
        carries a TOUCH line with the command. -> {dir, base, base_sha, library_sha, manifest, verified, text}."""
        jt = _jtmod()
        w = jt.has_wire(pick)
        base = files_sha_full(pick)
        if w["rust"] and w["bridge"]:
            return {"dir": str(pick), "present": True, "base_sha": base[:8], "verified": None,
                    "text": "the library already carries the touch wire"}
        out = jt.out_dir(pick, LIBS)
        mp = out.with_name(out.name + ".json")

        def usable(man) -> bool:
            return (isinstance(man, dict) and man.get("format") == jt.FORMAT and bool((man.get("gate") or {}).get("ok"))
                    and (man.get("base") or {}).get("library_sha256") == base and out.is_dir()
                    and files_sha_full(out) == man.get("library_sha256"))

        man = jload(mp)
        reused = usable(man)
        if not reused:
            if self.w.dry:
                self.w.out(f"  WOULD graft the touch wire onto {pick} -> {out} (scripts/jltouch.py graft)")
                return {"dir": str(pick), "dry": True, "text": "dry run: not grafted"}
            fd, tmp = tempfile.mkstemp(prefix=f"jltouch-exam-{n}-", suffix=".json")
            with os.fdopen(fd, "w") as f:
                json.dump(exam_n, f)
            try:
                self.say(f"lineage {n}: era-2 exam (D99 note 4): grafting the touch wire onto the seed `{base[:8]}` "
                         f"({pick}) -> {out}")
                r = self.w.sh(["python3", str(Path(__file__).resolve().with_name("jltouch.py")), "graft", "--seed",
                               str(pick), "--out", str(out), "--exam", tmp, "--force"], TOUCH_GRAFT_TIMEOUT_S)
            finally:
                Path(tmp).unlink(missing_ok=True)
            man = jload(mp)
            if not usable(man):
                tail = " | ".join(x for x in (r.stderr or r.stdout or "").strip().splitlines()[-4:])[-800:]
                why = (f"lineage {n}'s exam is era {exam_n.get('era')} (D99 note 4): its seed library must carry the "
                       f"touch wire, and the graft of `{base[:8]}` ({pick}) failed (rc {r.returncode}): "
                       f"{tail or 'no output'}. No Era-2 freeze without it. Hegemon: fix the wire patch for this "
                       f"library or pick another seed; `python3 scripts/jltouch.py check --seed {pick}` says why")
                self.say(f"TOUCH GRAFT FAILED: {why}")
                self.w.write(touch_status_path(n), json.dumps({"status": "failed", "base": str(pick), "at":
                                                               iso(self.w.now()), "line": why[:600]}, indent=1) + "\n")
                self.seed_block(m, n, why)
        verified = bool(man.get("ok"))
        ident = man.get("identity") or {}
        n_id = sum((c or {}).get("identical", 0) for r_ in (ident.get("logs") or {}).values() for c in r_.values())
        n_all = sum((c or {}).get("n", 0) for r_ in (ident.get("logs") or {}).values() for c in r_.values())
        text = (f"jltouch {man.get('build_id')}, {'reused' if reused else 'grafted now'}, code gate passed; box "
                + (f"identity {n_id}/{n_all} answers identical on {(man.get('box') or {}).get('name')}" if verified
                   else "check and behaviour identity NOT run yet"))
        line = (f"lineage {n}'s seed `{man.get('library_sha')}` = `{base[:8]}` + the touch wire ({text})"
                + ("" if verified else f"; run `python3 scripts/jltouch.py verify --seed {out} --box i-... "
                                       f"--id-logs <train shift logs> --prepare` on one of our boxes"))
        self.w.write(touch_status_path(n), json.dumps({"status": "verified" if verified else "gate-only", "base": str(pick),
                                                       "graft": str(out), "at": iso(self.w.now()), "line": line},
                                                      indent=1) + "\n")
        self.say(f"lineage {n}: {line}")
        self.event(n, {"event": "note", "side": "teacher", "actor": "lineages", "summary": f"D99 note 4: {line}"[:600]})
        return {"dir": str(out), "base": str(pick), "base_sha": base[:8], "library_sha": man.get("library_sha"),
                "manifest": str(mp), "verified": verified, "reused": reused, "text": text}

    def seed_block(self, m: int, n: int, why: str) -> None:
        """A seed that disagrees with lineage n's exam: a `seed-blocked` event in lineage n's events (once per reason;
        the driver retries hourly) and BLOCKED with the reason."""
        p = run_dir(n) / "events.jsonl"
        seen = p.read_text() if p.exists() else ""
        if json.dumps(why) not in seen:
            self.event(n, {"event": "seed-blocked", "side": "teacher", "actor": "lineages", "summary": why})
        self.block(m, why)

    def seed(self, m: int, n: int, ended: dict, st: dict, b: dict, exam_n: dict | None = None) -> dict:
        """runs/lineage-n/seed-library{,.json}: the adopted champion's first shipped night library, else lineage m's
        seed library; or the operator's override (driver/seed-override-lineage-n.json, D56) when it is valid for lineage
        n's exam. A harness patch (the override's, or lineage m's carried when m was not adopted) goes into
        runs/lineage-n/seed-harness/ (jane/ on main + the patch), the harness the core seeds from (JH_SEED_HARNESS).
        Blocked when the exam's `night.library` and the seed disagree (Rust nights on a Python seed, or the reverse).
        Fixed before any number of lineage n; decided again only when the override file or the exam's key changed."""
        exam_n = self.exam_for_seed(m, n) if exam_n is None else exam_n
        ov = self.read_override(n, exam_n)
        basis = {"override": ov["file_sha256"] if ov else None, "rust_key": exam_has(exam_n, RUST_KEY)}
        if touch_needed(exam_n):   # D99 note 4 (era-2 exams only: an Era-1 basis is unchanged)
            basis["touch"] = _jtmod().WIRE_SHA[:12]
        if b.get("seed") and (run_dir(n) / "seed-library").exists() and b["seed"].get("basis", basis) == basis:
            return b["seed"]
        rm = run_dir(m)
        champ, seedc = st.get("champion") or {}, st.get("seed") or {}
        if ended.get("adopted"):
            rnd = jload(rm / "rounds" / champ.get("id", "?") / "round.json", {}) or {}
            lib_in = Path(rnd.get("library_in") or "")
            if not lib_in.is_dir():
                self.block(m, f"champion {champ.get('id')} has no round.json library_in")
            in_sha, pick, k = files_sha(lib_in), lib_in, None
            for i, p in enumerate(rnd.get("library_outs") or [rnd.get("library_out")]):
                if p and Path(p).is_dir() and files_sha(Path(p)) != in_sha:
                    pick, k = Path(p), i
                    break
            why = (f"night {k} is the first of its nights that shipped a new library" if k is not None else
                   "none of its nights shipped, so the library its round started from")
            harness = f"harness `{champ.get('id')}` \"{champ.get('label', '')}\" (lineage {m}'s adopted champion)"
            label = f"lineage {m} champion {champ.get('id')} + its night-{k if k is not None else 'in'} library"
        else:
            rnd = jload(rm / "rounds" / seedc.get("id", "?") / "round.json", {}) or {}
            prev = rm / "seed-library"
            pick = prev if prev.is_dir() else Path(rnd.get("library_in") or LIBS / "base-r1")
            k = None
            why = f"lineage {m} was not adopted, so its seed library"
            harness = f"lineage {m}'s seed harness (jane/ on main)"
            label = (jload(run_dir(m) / "seed-library.json", {}) or {}).get("label") or "Jane r1 library + current harness"
        # the harness patch: the override's, else (not adopted) the one lineage m itself ran with; adopted = the
        # champion's harness, already in jane/ on main
        patch: dict[str, str] = {}
        patch_from = None
        if ov and ov["use"]:
            doc = ov["doc"]
            pick, k = Path(doc["library"]), None
            why = f"operator seed override `{ov['file']}` by {doc['by']}: {doc['desc']}"
            label = str(doc["label"])
            patch = {rel: Path(src).read_text() for rel, src in sorted((doc.get("harness_patch") or {}).items())}
            patch_from = f"the override `{override_path(n).name}`"
        elif not ended.get("adopted") and (rm / "seed-harness-patch").is_dir():
            pd = rm / "seed-harness-patch"
            patch = {p.relative_to(pd).as_posix(): p.read_text() for p in sorted(pd.rglob("*")) if p.is_file()}
            patch_from = f"lineage {m}'s seed harness patch"
        if ov:
            self.say(f"seed override for lineage {n} ({ov['file']}): " +
                     ("used" if ov["use"] else "IGNORED: " + "; ".join(ov["reasons"])))
        if not pick.is_dir():
            self.block(m, f"seed library {pick} is missing")
        touch = None
        if touch_needed(exam_n) and is_rust_library(pick):   # D99 note 4: the boundary's chosen library + the graft
            touch = self.touch_graft(m, n, pick, exam_n)   # Blocked (fail closed) when it cannot be grafted
            if touch.get("dir") and Path(touch["dir"]) != pick:
                why = f"{why}; touch wire grafted onto `{files_sha(pick)}` ({touch['text']})"
                label = f"{label} + touch wire"
                pick = Path(touch["dir"])
        sha = files_sha(pick)
        main_h = {f: self.show_main(f"jane/{f}") or "" for f in HARNESS_FILES}
        eff_h = {**main_h, **{f: t for f, t in patch.items() if f in HARNESS_FILES}}
        if patch:
            harness = f"{harness} with {', '.join(sorted(patch))} from {patch_from}"
        eff_h0 = eff_h
        fixes = seed_text_fixes(n, eff_h)   # D73: whichever seed it is, its harness text gets the seed-text fix
        if fixes:
            patch = {**patch, **fixes}
            eff_h = {**eff_h, **fixes}
            harness = f"{harness}; seed-text fix D73 in {', '.join(sorted(fixes))}"
        desc = f"{harness}, library `{sha}` ({why}; from `{pick}`)"
        want = adoptable_files(champ.get("files")) if ended.get("adopted") else seedc.get("files")
        if want and not self.w.dry and harness_sha(want) != harness_sha(eff_h0) and \
                not (ended.get("adopted") and b.get("harness_commit")):
            diff = [f for f in HARNESS_FILES if (want or {}).get(f) != eff_h0.get(f)]
            desc += f"; note: jane/ on main differs from it in {', '.join(diff)} (changed on main since; the core seeds from jane/)"
        # D56: Rust nights need a Rust seed (library and crystallizer skill), Python nights a Python one
        rust_key, rust_lib = basis["rust_key"], is_rust_library(pick)
        rust_skill = is_rust_skill(eff_h.get("skills/crystallizer/SKILL.md"))
        ov_txt = (f"the seed override {ov['file']} is " + ("used" if ov["use"] else "ignored: " + "; ".join(ov["reasons"]))
                  if ov else f"there is no seed override ({override_path(n)})")
        if rust_key and not (rust_lib and rust_skill):
            self.seed_block(m, n, f"lineage {n}'s exam carries `{RUST_KEY}` (Rust nights) but its seed is not Rust "
                          f"(library `{pick}` {'is' if rust_lib else 'is not'} a Rust library, the crystallizer skill "
                          f"{'is' if rust_skill else 'is not'} the Rust one); {ov_txt}. Hegemon: write a valid "
                          f"{override_path(n)} (a jlseed-built library, its sha, the Rust skill as harness_patch, "
                          f"requires_exam_key {RUST_KEY}) or take `{RUST_KEY}` out of pack/exams/lineage-{n}.json "
                          "(docs/operations/lineages.md, 'Seeding a lineage on the Rust library')")
        if not rust_key and (rust_lib or rust_skill):
            self.seed_block(m, n, f"lineage {n}'s exam has no `{RUST_KEY}` (Python nights) but its seed is Rust (library "
                          f"`{pick}` {'is' if rust_lib else 'is not'} a Rust library, the crystallizer skill "
                          f"{'is' if rust_skill else 'is not'} the Rust one); {ov_txt}. Hegemon: keep `{RUST_KEY}` in "
                          f"pack/exams/lineage-{n}.json, or write {override_path(n)} with a Python seed")
        seed = {"harness": champ.get("id") if ended.get("adopted") else seedc.get("id"), "library": str(pick),
                "library_sha": sha, "night": k, "why": why, "desc": desc, "label": label, "from_lineage": m,
                "adopted": bool(ended.get("adopted")), "path": "override" if ov and ov["use"] else "carry-over",
                "basis": basis}
        if ov:
            seed["override"] = {"file": ov["file"], "file_sha256": ov["file_sha256"], "used": ov["use"],
                                "reasons": ov["reasons"], "by": ov["doc"].get("by")}
        if touch:
            seed["touch"] = {k: v for k, v in touch.items() if k != "text"}
        dst = run_dir(n) / "seed-library"
        self.w.copy_library(pick, dst)
        if not self.w.dry and files_sha(dst) != sha:
            self.block(m, f"copied seed library sha {files_sha(dst)} != {sha}")
        hd, pd = run_dir(n) / "seed-harness", run_dir(n) / "seed-harness-patch"
        for d in (hd, pd):
            if d.exists() and not self.w.dry:
                shutil.rmtree(d)
        if patch:   # the full harness the core seeds from (jane/ on main + the patch) and the patch alone (carried on)
            files = {f: main_h[f] for f in HARNESS_FILES}
            files.update({f: t for f in sorted(OPTIONAL_HARNESS_FILES) if (t := self.show_main(f"jane/{f}"))})
            files.update(patch)
            for rel, text in files.items():
                self.w.write(hd / rel, text)
            for rel, text in patch.items():
                self.w.write(pd / rel, text)
            seed["harness_dir"] = str(hd)
            seed["harness_files_sha"] = harness_sha(files)
            seed["harness_patch"] = {rel: hashlib.sha256(t.encode()).hexdigest() for rel, t in patch.items()}
        self.w.write(run_dir(n) / "seed-library.json", json.dumps(seed, indent=1) + "\n")
        b["seed"] = seed
        self.event(n, {"event": "seed-chosen", "side": "teacher", "actor": "lineages", "path": seed["path"],
                       "library_sha": sha, "summary": desc,
                       **({"override": seed["override"]} if ov else {}),
                       **({"harness_patch": sorted(patch)} if patch else {})})
        self.say(f"seed for lineage {n} ({seed['path']}): {desc}")
        return seed

    # ---- start a frozen lineage
    def start(self, n: int) -> str:
        return self.gated(n, "start_blocked", lambda: self.start_steps(n))

    def start_steps(self, n: int) -> str:
        # R2-AS2 §3: refuse to start any lineage beyond a completed terminal lineage.
        prev_term = project_terminal_reason(n - 1) if n > 1 else None
        if prev_term:
            self.block(n, f"refusing to start lineage {n}: {prev_term}")
        run = run_dir(n)
        d = self.dj(n)
        self.require_quiet(f"start lineage {n}")
        prev = run_dir(n - 1)
        if prev.exists() and (prev / "ADOPTION-RULE.md").exists() and not (prev / "ended.json").exists() and \
                not started(n):
            raise Wait(f"lineage {n} is frozen but lineage {n - 1} has not ended")
        rule = self.rule_text(n)
        want = rule_digest(rule)
        flog = self.tail(run / "freeze.log", 400)
        fz = re.findall(rf"lineage {n} frozen: exam ([0-9a-f]{{16}})", flog)
        live = self.w.core_digest(n)
        if not want or not live or want != live or (fz and fz[-1] != want):
            self.block(n, f"lineage {n} exam digest mismatch: rule {want}, freeze {fz[-1] if fz else '-'}, "
                          f"live checkout {LIVE} {live}; not starting")
        vault, other = self.live_dirt()
        if other or vault:
            self.block(n, f"live checkout {LIVE} is dirty before the start: {(other + vault)[:8]}")
        ex = LIVE / f"pack/exams/lineage-{n}.json"
        if ex.exists():   # D104: never start into an exam the round's own readers disagree with
            self.conformance_gate(n, LIVE, ex, "before the start")
        lib = run / "seed-library"
        seed = d.get("seed") or jload(run / "seed-library.json", {}) or {}
        if lib.exists() and seed:
            seed = self.seed_matches_exam(n, d, seed)
        if lib.exists() and seed.get("library_sha") and files_sha(lib) != seed["library_sha"]:
            self.block(n, f"lineage {n} seed-library sha {files_sha(lib)} != recorded {seed['library_sha']}")
        hd = run / "seed-harness"
        if seed.get("harness_dir"):
            got = harness_sha({p.relative_to(hd).as_posix(): p.read_text() for p in sorted(hd.rglob("*")) if p.is_file()}) \
                if hd.is_dir() else "missing"
            if got != seed.get("harness_files_sha"):
                self.block(n, f"lineage {n} seed-harness {got} != recorded {seed.get('harness_files_sha')}")
        elif hd.exists():
            self.block(n, f"lineage {n} has a seed-harness/ its seed-library.json does not record")
        exam_obj = load_lineage_exam(n)
        rule_gens = rule_generations(rule)
        horizon = terminal_horizon(n, rule, exam_obj)
        saved_plan = d.get("planned")
        if horizon is not None:
            fix_gens, fix_cands = horizon
            if rule_gens != fix_gens:
                self.block(n, f"lineage {n} terminal horizon mismatch: ADOPTION-RULE parses {rule_gens} gen(s), "
                              f"expected fixed {fix_gens}")
            if isinstance(saved_plan, dict):
                if saved_plan.get("generations") is not None and int(saved_plan["generations"]) != fix_gens:
                    self.block(n, f"lineage {n} stale/conflicting driver.json planned.generations="
                                  f"{saved_plan['generations']} != fixed {fix_gens}; refusing start")
                if saved_plan.get("candidates") is not None and int(saved_plan["candidates"]) != fix_cands:
                    self.block(n, f"lineage {n} stale/conflicting driver.json planned.candidates="
                                  f"{saved_plan['candidates']} != fixed {fix_cands}; refusing start")
            plan = {"generations": fix_gens, "candidates": fix_cands,
                    "bar": (saved_plan or {}).get("bar", DEFAULTS["bar"]) if isinstance(saved_plan, dict) else DEFAULTS["bar"]}
        else:
            if isinstance(saved_plan, dict) and saved_plan.get("generations") is not None and \
                    int(saved_plan["generations"]) != rule_gens:
                self.block(n, f"lineage {n} stale/conflicting driver.json planned.generations="
                              f"{saved_plan['generations']} != ADOPTION-RULE {rule_gens}; refusing start")
            plan = saved_plan or {**DEFAULTS, "generations": rule_gens}
        slot_err = draft_slots_problem(n, int(plan.get("candidates", DEFAULTS["candidates"])), exam_obj, gen=1)
        if slot_err:
            self.block(n, slot_err)
        # R2-AS2 §1-2 (Astra #1 + Fable #2): persist RUN/TERMINAL-FINAL at lineage start from the frozen exam so both
        # driver and core enforce the exact same contract even if main's exam file changes later.
        if exam_obj.get("terminal_final_always") is True:
            req_gen = int(plan.get("generations", 1))
            marker_payload = {
                "lineage": n,
                "terminal_final_always": True,
                "required_gen": req_gen,
                "exam_digest": want,
                "written_at": iso(self.w.now()),
                "written_by": "scripts/lineages.py:start_steps",
            }
            existing_marker, existing_err = read_terminal_final_marker(n)
            if existing_err is not None:
                self.block(n, f"lineage {n}: {existing_err}")
            if existing_marker is not None:
                if (existing_marker.get("required_gen", 1) != req_gen
                        or existing_marker.get("terminal_final_always") is not True
                        or (existing_marker.get("exam_digest") and existing_marker.get("exam_digest") != want)):
                    self.block(n, f"lineage {n}: existing {run / 'TERMINAL-FINAL'} conflicts with frozen exam "
                                  f"(existing={existing_marker!r}, want required_gen={req_gen}, exam_digest={want})")
            else:
                self.w.write(run / "TERMINAL-FINAL", json.dumps(marker_payload, indent=1) + "\n")
        # R2-AS2 §3 (Fable #3): persist DRIVER_DIR/PROJECT-TERMINAL at start when frozen exam marks last_lineage=true.
        self.ensure_project_terminal_marker(n, exam_obj, source="start_steps")
        # D101 (no budget): a lineage starts without --max-usd (the core's check is optional: core/loop.ts maxUsd)
        argv = ["start", str(n), "--generations", str(plan.get("generations", 8)), "--candidates",
                str(plan.get("candidates", 3)), "--bar", f"{plan.get('bar', 0.95):g}"]
        t = self.w.now()
        commit = self.w.git(LIVE, "rev-parse", "--short", "HEAD", mutating=False).stdout.strip()
        d.update({"args": {"generations": plan.get("generations", 8), "candidates": plan.get("candidates", 3),
                           "max_usd": None, "bar": plan.get("bar", 0.95)},
                  "start_argv": argv, "checkout": str(LIVE), "commit": commit, "examDigest": want,
                  "invocation": {"id": "", "log_offset": 0}})
        self.save_dj(n, d)
        cap = self.capacity_at_start(n, d, int(plan.get("candidates", 3)))   # D63, lineage 4+: RUN/capacity.json
        r = self.w.lineage_sh(argv, env=self.night_env(n) or None)   # first output comes long after systemd-run returns
        if r.returncode:
            self.block(n, f"lineage.sh {' '.join(argv)} failed: {(r.stderr or r.stdout)[-400:]}")
        self.w.append(run / "lineage.log", f"{iso(t)} lineages: start lineage {n} from {LIVE} @ {commit}: "
                                           f"lineage.sh {' '.join(argv)}\n")
        d["started_at"] = iso(t)
        self.save_dj(n, d)
        self.event(n, {"event": "note", "side": "system", "actor": "lineages", "examDigest": want,
                       "summary": f"lineage {n} started by the lineage driver from {LIVE} @ {commit}: "
                                  f"lineage.sh {' '.join(argv)}; seed: {seed.get('desc', 'jane/ + base library')}"})
        self.era_marker(n, want)
        self.world_marker(n, want)
        if cap:
            self.event(n, {"event": "capacity-plan", "side": "system", "actor": "lineages", "examDigest": want,
                           **{k: cap.get(k) for k in CAP_EVENT_FIELDS},
                           "summary": f"capacity plan: {cap.get('planned_lanes')} Isaac lanes planned "
                                      f"({cap.get('lanes_needed')} needed), at most {cap.get('nights_max')} nights at once"})
        self.did(f"lineage {n} started (exam {want}, lineage.sh {' '.join(argv)})", f"watch jane-lineage-{n}")
        self.post_start(n, d)
        return f"lineage {n}: started"

    def era_marker(self, n: int, digest: str) -> None:
        """D99: the first lineage whose exam is era k (k >= 2) places the Ansible lifetime chart's planned `era-<k>`
        marker at its gen 0: one `lifetime-marker` event (contract: ansible contract/CONTRACT.md, `marker` id, lineage,
        gen). Only when lineage n-1's exam is of an earlier era (an Era-1 exam has no `era` key) and the marker is not in
        lineage n's events yet. Never blocks a start: any failure is a driver.log line."""
        try:
            exam_n = json.loads((LIVE / "pack" / "exams" / f"lineage-{n}.json").read_text())
            prev = jload(LIVE / "pack" / "exams" / f"lineage-{n - 1}.json", {}) or {}
            era, era_prev = int(exam_n.get("era") or 1), int(prev.get("era") or 1)
            if era < 2 or era <= era_prev:
                return
            mid = f"era-{era}"
            p = run_dir(n) / "events.jsonl"
            if p.exists() and f'"marker": "{mid}"' in p.read_text():
                return
            fams = exam_n.get("families") or []
            self.event(n, {"event": "lifetime-marker", "side": "system", "actor": "lineages", "examDigest": digest,
                           "marker": mid, "label": f"Era {era}: task families {', '.join(str(f) for f in fams)}",
                           "lineage": f"lineage-{n}", "gen": 0, "refs": ["D99"],
                           "detail": (f"Era {era} starts: lineage {n} learns and is tested on task families "
                                      f"{', '.join(str(f) for f in fams)} (exam era {era}, step "
                                      f"{(exam_n.get('era2_step') or {}).get('n', '-')}). A family score measures "
                                      f"Jane's decisions and recoveries on top of a scripted motion, not Jane "
                                      f"inventing the motion."),
                           "source": f"pack/exams/lineage-{n}.json era, families; scripts/lineages.py era_marker",
                           "summary": f"lifetime marker {mid}: lineage {n} gen 0 (exam era {era})"})
        except Exception as e:  # noqa: BLE001 - a marker never blocks a start
            self.say(f"lineage {n}: era marker not written: {type(e).__name__}: {e}")

    def world_marker(self, n: int, digest: str) -> None:
        """D99 notes 20 and 22: a world change at a boundary (lineage 10: `world-l10`, the physics layer) places one
        Ansible lifetime-chart marker at gen 0 of the first lineage whose exam names it (`world_marker` {id, label, refs,
        detail}), the same way era_marker does. Only when lineage n-1's exam names another id (or none) and the marker
        is not in lineage n's events yet. Never blocks a start: any failure is a driver.log line."""
        try:
            wm = (jload(LIVE / "pack" / "exams" / f"lineage-{n}.json", {}) or {}).get("world_marker") or {}
            prev = (jload(LIVE / "pack" / "exams" / f"lineage-{n - 1}.json", {}) or {}).get("world_marker") or {}
            mid = str(wm.get("id") or "")
            if not mid or mid == str(prev.get("id") or ""):
                return
            p = run_dir(n) / "events.jsonl"
            if p.exists() and f'"marker": "{mid}"' in p.read_text():
                return
            self.event(n, {"event": "lifetime-marker", "side": "system", "actor": "lineages", "examDigest": digest,
                           "marker": mid, "label": str(wm.get("label") or mid), "lineage": f"lineage-{n}", "gen": 0,
                           "refs": list(wm.get("refs") or []), "detail": str(wm.get("detail") or ""),
                           "source": f"pack/exams/lineage-{n}.json world_marker; scripts/lineages.py world_marker",
                           "summary": f"lifetime marker {mid}: lineage {n} gen 0"})
        except Exception as e:  # noqa: BLE001 - a marker never blocks a start
            self.say(f"lineage {n}: world marker not written: {type(e).__name__}: {e}")

    # ---- D63: the capacity plan at a lineage's start and the warm pool while it runs (lineage 4+ only)
    def capacity_at_start(self, n: int, d: dict, candidates: int) -> dict | None:
        """RUN/capacity.json from the plan (scripts/capacity_plan.py): what the nights need, what spot reaches today,
        nights_max. An existing file (an operator's) is kept. The pre-registered lineages/lineage-N/capacity-plan.json
        may pin fields (`override`). Never blocks the start: a failure starts the lineage without a plan."""
        if n < SPEED_FROM:
            return None
        run = run_dir(n)
        p = run / "capacity.json"
        try:
            if p.exists():
                cap = jload(p, {}) or {}
            else:
                cap = self.build_capacity(n, candidates)
                self.w.write(p, json.dumps(cap, indent=1) + "\n")
            d["capacity"] = {k: cap.get(k) for k in CAP_EVENT_FIELDS}
            self.save_dj(n, d)
            self.say(f"lineage {n} capacity plan: {cap.get('planned_lanes')} lanes, nights_max {cap.get('nights_max')}")
            return cap
        except Exception as e:  # noqa: BLE001 - D63 never stops a start
            self.say(f"lineage {n}: no capacity plan written ({e!r})")
            return None

    def build_capacity(self, n: int, candidates: int) -> dict:
        """RUN/capacity.json's content (D63/D64): the plan from scripts/capacity_plan.py with the pre-registered plan
        (pre_capacity_plan: lineage n's own, else the latest earlier lineage's), its sha recorded as `plan_sha`."""
        run = run_dir(n)
        cp = _capacity_plan()
        exam = json.loads((LIVE / f"pack/exams/lineage-{n}.json").read_text())
        recipe = run / "seed-harness/skills/crystallizer/recipe.json"
        mc = cp.max_cells_of(recipe if recipe.exists() else LIVE / "jane/skills/crystallizer/recipe.json")
        pre, pre_from, pre_sha = pre_capacity_plan(n)
        od = pre.get("on_demand") or None   # D64: the pre-registered on-demand fill (lineage 4+)
        need = cp.build(exam, candidates, None, mc, od=od)
        odr = None
        if od:
            reach, odr, src = self.w.fleet_reach_od(cp.CAMPAIGN, need["lanes_target"], od.get("regions") or cp.OD_REGIONS)
        else:
            reach, src = self.w.fleet_reach(cp.CAMPAIGN, need["lanes_needed"])
        if reach is None:   # fall back to what runs now (never more than the fleet showed)
            st = jload(FLEET_DIR / "status.json", {}) or {}
            reach, src = cp.live_lanes(st, cp.CAMPAIGN), f"{src}; live lanes from fleet status.json"
        cap = cp.build(exam, candidates, reach, mc, now=self.w.now(), source=src, od=od, od_reach=odr)
        over = {k: v for k, v in (pre.get("override") or {}).items() if k in CAP_EVENT_FIELDS}
        if over:
            cap.update(over, override=over)
        if pre_sha:
            cap.update(plan_sha=pre_sha, plan_from=pre_from)
        return cap

    def capacity_refresh(self, n: int, d: dict) -> None:
        """Nov 20 (overseer: lineage 5 ran 60 lanes, not lineage 4's 70-lane floor): lineages/lineage-5/capacity-plan.json
        was never written, so lineage 5 planned spot-only 48. While lineage n runs, when its OWN pre-registered plan's sha
        differs from RUN/capacity.json's `plan_sha`, re-plan once (the old file kept as capacity.json.prev-<HHMMZ>), so
        a plan landed mid-lineage takes effect at the next warm-pool pass. Never raises."""
        try:
            if n < SPEED_FROM:
                return
            own = LIVE / f"lineages/lineage-{n}/capacity-plan.json"
            if not own.exists():
                return
            run = run_dir(n)
            p = run / "capacity.json"
            cur = jload(p, {}) or {}
            sha = hashlib.sha256(own.read_bytes()).hexdigest()[:16]
            if cur.get("plan_sha") == sha:
                return
            args = {**DEFAULTS, **(d.get("args") or {})}
            cap = self.build_capacity(n, int(args.get("candidates") or 3))
            if p.exists():
                self.w.write(p.with_name(f"capacity.json.prev-{time.strftime('%H%MZ', time.gmtime(self.w.now()))}"),
                             p.read_text())
            self.w.write(p, json.dumps(cap, indent=1) + "\n")
            d["capacity"] = {k: cap.get(k) for k in CAP_EVENT_FIELDS}
            d.setdefault("warm", {}).pop("last_up", None)   # the new plan's first top-up is not held by the 30-min window
            self.save_dj(n, d)
            summary = (f"capacity re-planned from {own.relative_to(LIVE)} ({sha}): {cur.get('planned_lanes')} -> "
                       f"{cap.get('planned_lanes')} lanes ({cap.get('why', '')[-160:]})")
            self.w.append(run / "change-ledger.jsonl", json.dumps({
                "schemaVersion": 1, "ts": iso(self.w.now()), "side": "teacher", "actor": "lineages", "kind": "apparatus-fix",
                "subject": "capacity plan", "summary": summary}) + "\n")
            self.event(n, {"event": "note", "side": "system", "actor": "lineages", "summary": summary})
            self.did(f"lineage {n}: {summary}")
        except Exception as e:  # noqa: BLE001 - the warm pool keeps the old plan
            self.say(f"lineage {n}: capacity re-plan skipped ({e!r})")

    def keep_warm(self, n: int, d: dict) -> None:
        """D63 warm pool: while lineage n >= 4 runs (generations, drafting, between generations), keep its campaign at
        RUN/capacity.json planned_lanes: when the fleet's live ready lanes fall short, one `fleet up` (spot, the
        fleet's own rules) at most every 30 min. Holds (launches nothing) with a STOP armed, on a stale fleet status,
        with driver/warm-off or JH_WARM_POOL=0. Never raises. No dollar cap or spend hold (D101).
        D64 on-demand fill (capacity.json `od_regions`): the `fleet up` adds on-demand G in `od_regions` after spot
        (quota-bound); on-demand boxes go first: with a STOP armed, or when the live lanes exceed the plan (or its
        on-demand floor), the campaign's idle on-demand boxes (no lanes of ours) are stopped (release_on_demand)."""
        try:
            if n < SPEED_FROM or os.environ.get("JH_WARM_POOL", "1") == "0" or (DRIVER_DIR / "warm-off").exists():
                return
            if project_terminal_reason(n - 1) or ((run_dir(n) / "ended.json").exists() and project_terminal_reason(n)):
                return
            run = run_dir(n)
            plan = jload(run / "capacity.json", {}) or {}
            want, camp = int(plan.get("planned_lanes") or 0), str(plan.get("campaign") or "jh-l1")
            od_fill = od_on(plan)
            # overseer, Nov 19: with `od_floor` on-demand only while the live lanes are under it (the lane minimum)
            od_floor = int(plan["od_floor"]) if od_fill and plan.get("od_floor") is not None else None
            if (run / "STOP").exists():
                if od_fill:
                    self.release_on_demand(n, d, "a STOP is armed")
                return
            if want <= 0:
                return
            st = jload(FLEET_DIR / "status.json", {}) or {}
            if self.w.now() - float(st.get("ts") or 0) > STATUS_FRESH_S:
                return
            have = _capacity_plan().live_lanes(st, camp)
            w = d.setdefault("warm", {})
            if self.restore_kinds(n, d, w, camp, st):   # gpu_kinds (lineage 11+): a missing kind first, by type
                return
            keep = want if od_floor is None else min(want, od_floor)
            if od_fill and have > keep:
                self.release_on_demand(n, d, f"{have} live lanes over the plan's {want}" if od_floor is None else
                                       f"{have} live lanes over the on-demand floor {keep}", keep=keep)
            if have >= want:
                if w.get("short"):
                    w.pop("short", None)
                    self.save_dj(n, d)
                return
            if w.get("last_up") and self.w.now() - parse_iso(w["last_up"]) < WARM_EVERY_S:
                return
            if self.w.unit_active(f"jh-warm-lineage-{n}"):
                return
            od = {"regions": list(plan.get("od_regions") or _capacity_plan().OD_REGIONS)} if od_fill else None
            if od and od_floor is not None and have >= od_floor:
                od = None                               # spot keeps the floor: spot only toward the plan
            up_to = want if not od or od_floor is None else min(want, od_floor)
            msg = self.w.warm_up(n, camp, up_to, od) if od else self.w.warm_up(n, camp, up_to)
            w.update(last_up=iso(self.w.now()), short=True, live=have, planned=want, result=msg,
                     **({"up_to": up_to} if up_to != want else {}))
            self.save_dj(n, d)
            self.event(n, {"event": "warm-pool", "side": "system", "actor": "lineages", "campaign": camp,
                           "lanes_live": have, "lanes_planned": want,
                           "summary": f"warm pool: {camp} {have} of {want} planned lanes live; fleet up to {up_to} "
                                      f"{'(spot, then on-demand) ' if od else ''}({msg})"})
            self.did(f"warm pool: lineage {n} {camp} {have} of {want} lanes live; fleet up to {up_to} ({msg})")
        except Exception as e:  # noqa: BLE001 - the warm pool never breaks the driver
            self.say(f"warm pool: lineage {n}: skipped ({e!r})")

    def restore_kinds(self, n: int, d: dict, w: dict, camp: str, st: dict) -> bool:
        """D122 addendum item 2, Hegemon's wait rule (only when lineage n's exam has `gpu_kinds`; lineages 1-10: False at
        once, the warm pool exactly as before). A kind whose scored cells wait with no box of it (RUN/GPU-KIND-WAITING.json,
        the lanes' entries) or that has fewer boxes up (fleet status: running or pending, any readiness) than
        $FLEET_DIR/launch-types.json plans for its types ({"plan": {campaign: {type: boxes}}}) is restored FIRST, by
        type: `fleet up --type <its types>` for its missing boxes (at least one while cells wait for it), at most every
        WARM_EVERY_S per kind. The lane-count top-up (the type ladder, which starts the first type, never the missing
        kind) waits while a kind restore is in flight. True = a kind restore ran or is in flight (the top-up waits)."""
        exam = jload(LIVE / "pack" / "exams" / f"lineage-{n}.json", {}) or {}
        gk = exam.get("gpu_kinds") if isinstance(exam, dict) else None
        if not isinstance(gk, dict) or not isinstance(gk.get("kinds"), dict):
            return False
        lt = jload(FLEET_DIR / "launch-types.json", {}) or {}
        plan = ((lt.get("plan") or {}).get(camp) or {}) if isinstance(lt, dict) else {}
        ent = jload(run_dir(n) / "GPU-KIND-WAITING.json", {}) or {}
        waiting = {str(v.get("kind")) for v in ent.values() if isinstance(v, dict)}
        boxes = [b for b in st.get("boxes") or [] if b.get("campaign") == camp and b.get("state") in ("pending", "running")]
        lanes_now = sum(int(b.get("lanes") or 0) for b in boxes)
        ku = w.setdefault("kind_up", {})
        busy = False
        for kind, spec in sorted(gk["kinds"].items()):
            types = [str(t) for t in (spec or {}).get("types") or []]
            if not types:
                continue
            up = [b for b in boxes if b.get("type") in types]
            want = sum(int(plan.get(t) or 0) for t in types)
            missing = max(want - len(up), 1 if kind in waiting and not up else 0)
            if self.w.unit_active(f"jh-warm-lineage-{n}-kind-{kind}"):
                busy = True
                continue
            if missing <= 0:
                ku.pop(kind, None)
                continue
            if ku.get(kind) and self.w.now() - parse_iso(ku[kind]) < WARM_EVERY_S:
                # the last restore of this kind finished (its unit is not active) and the kind is still short (e.g. an
                # InsufficientInstanceCapacity start): retried after WARM_EVERY_S, but NOT busy, so the lane-count top-up
                # runs in the same tick (L14 Dec 8: an ICE on the 5th g7e.4xlarge held the 126-lane top-up for 2 h)
                self.say(f"warm pool: lineage {n} GPU kind {kind}: {len(up)} of {want} planned boxes up after the last "
                         f"restore ({ku[kind]}); retry after {WARM_EVERY_S // 60} min; the lane top-up is not held")
                continue
            per = int(fconfig_lanes(types[0]))
            msg = self.w.warm_up_types(n, camp, lanes_now + missing * per, types, kind)
            ku[kind] = iso(self.w.now())
            busy = True
            self.save_dj(n, d)
            why = "scored cells wait for it with no box of it" if kind in waiting and not up else \
                f"{len(up)} of {want} planned boxes up"
            self.event(n, {"event": "warm-pool", "side": "system", "actor": "lineages", "campaign": camp, "kind": kind,
                           "types": types, "boxes_up": len(up), "boxes_planned": want, "missing": missing,
                           "summary": f"warm pool: GPU kind {kind} first ({why}): fleet up --type {' --type '.join(types)} "
                                      f"for {missing} box(es) ({msg})"})
            self.did(f"warm pool: lineage {n} GPU kind {kind} restored first ({why}; {msg})")
        return busy

    def release_on_demand(self, n: int, d: dict, why: str, keep: int | None = None) -> list[str]:
        """D64: on-demand boxes go first. Stop the lineage campaign's running on-demand boxes that run none of our lanes
        (fresh fleet status), newest first; with `keep`, only while the live lanes stay >= keep. A box with lanes is
        left for a later pass (its cells finish: a stopped episode is never requeued here). At most every 10 min.
        Never raises; lineages < 4 and plans without the on-demand fill: nothing."""
        out: list[str] = []
        try:
            if n < SPEED_FROM:
                return out
            plan = jload(run_dir(n) / "capacity.json", {}) or {}
            if not od_on(plan):
                return out
            w = d.setdefault("warm", {})
            if w.get("last_release") and self.w.now() - parse_iso(w["last_release"]) < WARM_OD_RELEASE_EVERY_S:
                return out
            st = jload(FLEET_DIR / "status.json", {}) or {}
            if self.w.now() - float(st.get("ts") or 0) > STATUS_FRESH_S:
                return out
            cp = _capacity_plan()
            camp = str(plan.get("campaign") or "jh-l1")
            live = cp.live_lanes(st, camp)
            for b in cp.od_boxes(st, camp, jload(FLEET_DIR / "state.json", {}) or {}):
                if int((b.get("capacity") or {}).get("lanes_ours") or 0) > 0:
                    continue
                lanes = int(b.get("lanes") or 0)
                if keep is not None and live - lanes < keep:
                    continue
                msg = self.w.fleet_down_box(n, b["id"])
                live -= lanes
                out.append(b["id"])
                self.event(n, {"event": "warm-pool", "side": "system", "actor": "lineages", "campaign": camp,
                               "release": b["id"], "lifecycle": "on-demand", "lanes": lanes, "why": why,
                               "summary": f"warm pool: on-demand box {b.get('name') or b['id']} released first ({why}; "
                                          f"{msg})"})
            if out:
                w["last_release"] = iso(self.w.now())
                self.save_dj(n, d)
                self.did(f"warm pool: lineage {n}: {len(out)} on-demand box(es) released ({why})")
        except Exception as e:  # noqa: BLE001 - never breaks the driver
            self.say(f"warm pool: lineage {n}: on-demand release skipped ({e!r})")
        return out

    def seed_matches_exam(self, n: int, d: dict, seed: dict) -> dict:
        """D56, at the start of a driver-seeded lineage: the frozen exam's `night.library` and the seed must agree (a
        Rust library with the Rust crystallizer skill, or neither). They can differ only when the exam or the override
        changed between the seed step and the freeze: then the seed is decided again from the boundary record with the
        frozen exam (seed() blocks when no valid seed exists), and the event says the rule's seed line is stale."""
        exam = jload(LIVE / f"pack/exams/lineage-{n}.json")
        if not isinstance(exam, dict):
            return seed
        run = run_dir(n)
        key = exam_has(exam, RUST_KEY)
        skill = (run / "seed-harness" / "skills/crystallizer/SKILL.md") if seed.get("harness_dir") else \
            (LIVE / "jane/skills/crystallizer/SKILL.md")
        rust_lib = is_rust_library(run / "seed-library")
        rust_skill = is_rust_skill(skill.read_text(errors="replace") if skill.is_file() else "")
        # D99 note 4: an era-2 exam's Rust seed must carry the touch wire (the exam may have gained `era` after the seed
        # step); an Era-1 exam never looks
        touch_ok = not (touch_needed(exam) and rust_lib and not all(_jtmod().has_wire(run / "seed-library").values()))
        if touch_ok and ((key and rust_lib and rust_skill) or (not key and not rust_lib and not rust_skill)):
            return seed
        m = int(d.get("previous") or n - 1)
        dm = self.dj(m)
        b = dm.get("boundary")
        if not isinstance(b, dict):
            self.block(n, f"lineage {n}'s frozen exam {'carries' if key else 'has no'} `{RUST_KEY}` but its seed does "
                          f"not match (Rust library {rust_lib}, Rust skill {rust_skill}) and there is no boundary record "
                          f"of lineage {m} to decide the seed again from")
        b.pop("seed", None)
        ended = jload(run_dir(m) / "ended.json", {}) or {}
        st = jload(run_dir(m) / "state.json", {}) or {}
        new = self.seed(m, n, ended, st, b, exam_n=exam)   # Blocked when no valid seed exists
        self.save_dj(m, dm)
        d["seed"] = new
        self.save_dj(n, d)
        self.event(n, {"event": "note", "side": "teacher", "actor": "lineages",
                       "summary": f"lineage {n}: seed decided again at the start (the frozen exam "
                                  f"{'carries' if key else 'has no'} `{RUST_KEY}`"
                                  f"{'' if touch_ok else ' and is era 2 without the touch wire'}): {new['desc'][:300]}; "
                                  "the rule's seed line was written before and names the earlier seed"})
        return new

    def ft_progress(self, n: int, d: dict, st: dict) -> None:
        """D44: F is a headline every generation. Once per finished generation (state.json gen), the lineage's row in
        lineages/FIRST-TIME.md (F dev of the gen-0 seed and of the current champion) and a `First-time score` block in
        its STATUS.md. Only with a drawn first_time block; a failed push is retried at the next tick, never fatal."""
        cav = FT_CAVEATS.get(n)
        if cav and not d.get("ft_caveat_event") and not self.w.dry:   # the console's chart note (Ansible)
            self.event(n, {"event": "first-time-caveat", "side": "system", "actor": "lineages", "note": cav,
                           "short": FT_CAVEAT_SHORT.get(n, cav)})
            d["ft_caveat_event"] = iso(self.w.now())
            self.save_dj(n, d)
        gen = st.get("gen")
        ref_at = (ft_ref(n) or {}).get("at")   # D83: F_ref arriving mid-generation refreshes the rows too
        if gen is None or (d.get("ft_gen") == gen and d.get("ft_ref_at") == ref_at) or self.w.dry:
            return
        exam_txt = self.show_main(f"pack/exams/lineage-{n}.json")
        s = ft_summary(run_dir(n), json.loads(exam_txt)) if exam_txt else None
        if not s:   # no first-time block (lineages 1-2): remember the generation, look again at the next one
            d["ft_gen"], d["ft_ref_at"] = gen, ref_at
            self.save_dj(n, d)
            return
        self.ft_ref_event(n, d, s)
        try:
            self.commit_push(f"lineage {n} gen {gen}: first-time score F (champion {_f(s.get('f_champion')) or '-'}, "
                             f"seed gen 0 {_f(s.get('f_gen0')) or '-'})",
                             lambda repo: self.write_ft_status(repo, n, s))
        except Blocked as e:
            self.say(f"first-time status for lineage {n} gen {gen} not pushed yet: {e}")
            return
        d["ft_gen"], d["ft_ref_at"] = gen, s.get("f_ref_at", ref_at)
        self.save_dj(n, d)

    def ft_ref_event(self, n: int, d: dict, s: dict) -> None:
        """D83: one `first-time-reference` event per F_ref record {f_ref, f_champion, f_gen0, cells, valid} into lineage
        n's events.jsonl (the console). Measurement only; never fatal."""
        try:
            if s.get("f_ref") is None or d.get("ft_ref_event") == s.get("f_ref_at"):
                return
            r4 = lambda x: None if x is None else round(float(x), 4)  # noqa: E731
            self.event(n, {"event": "first-time-reference", "side": "system", "actor": "lineages", "f_ref": r4(s["f_ref"]),
                           "f_champion": r4(s.get("f_champion")), "f_gen0": r4(s.get("f_gen0")),
                           "cells": s.get("f_ref_cells"), "valid": s.get("f_ref_valid"), "reference": "ref-r1rs-2c7c6cb5",
                           "summary": f"F_ref {r4(s['f_ref'])} (the frozen D83 reference, L2 off, on this lineage's "
                                      f"first-time dev cells) next to F {r4(s.get('f_champion'))}"})
            d["ft_ref_event"] = s.get("f_ref_at")
            self.save_dj(n, d)
        except Exception as e:  # noqa: BLE001 - reporting only
            self.say(f"first-time-reference event for lineage {n}: {type(e).__name__}: {e}")

    def verdicts(self, n: int, d: dict, st: dict) -> None:
        """Overseer, Nov 19: every finished generation's verdict as a class, in STATUS.md ("Generations" block) and one
        `generation-verdict` event (the console): promoted; "significant, gate-blocked" (a candidate whose objective
        lower bound is above 0 and whose only failed gates are soft, VERDICT_SOFT_GATES: retained by the rule, but the
        gain is real); retained. Never fatal; a failed push is retried at the next tick."""
        if self.w.dry:
            return
        rows = verdict_rows(run_dir(n))
        done = [r for r in rows if r["decided"]]
        if not done or d.get("verdict_gen") == done[-1]["gen"]:
            return
        exam = jload(LIVE / f"pack/exams/lineage-{n}.json")
        for r in done:
            if r["gen"] > int(d.get("verdict_event_gen", -1)):
                self.event(n, {"event": "generation-verdict", "side": "teacher", "actor": "lineages", "gen": r["gen"],
                               "decision": r["decision"], "class": r["class"], "candidates": r["candidates"],
                               "summary": r["line"],
                               # D99 (an era-2 exam): the champion's per-family O/K/F after this verdict (additive)
                               **_e2mod().verdict_fields(run_dir(n), exam, r["gen"])})
                d["verdict_event_gen"] = r["gen"]
        self.save_dj(n, d)
        try:
            self.commit_push(f"lineage {n} gen {done[-1]['gen']}: verdicts ({done[-1]['class']})",
                             lambda repo: self.write_verdict_status(repo, n, done))
        except Blocked as e:
            self.say(f"verdict status for lineage {n} not pushed yet: {e}")
            return
        d["verdict_gen"] = done[-1]["gen"]
        self.save_dj(n, d)

    def write_verdict_status(self, repo: Path | None, n: int, rows: list[dict]) -> list[str]:
        rel = f"lineages/lineage-{n}/STATUS.md"
        if repo is None:
            return [rel]
        o, c = "<!-- lineages.py: verdicts -->", "<!-- /lineages.py: verdicts -->"
        block = (f"{o}\n## Generations (updated every generation by the driver)\n\n"
                 + "".join(f"- {r['line']}\n" for r in rows) + f"{c}\n")
        p = repo / rel
        cur = p.read_text() if p.exists() else f"# Lineage {n} — status\n"
        cur = (cur[:cur.index(o)] + block + cur[cur.index(c) + len(c) + 1:]) if o in cur and c in cur else \
            cur.rstrip("\n") + "\n\n" + block
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(cur)
        return [rel]

    def libscan(self, n: int, d: dict) -> None:
        """D108 rule 1: every night library that ships is scanned (scripts/libscan.py --library, read-only) before the
        generation's scores are read; one `libscan` event per shipped library (exit 0 clean, 3 a/b hit, 4 c) into
        events.jsonl and the table in RUN/libscan/<round>.txt. Never fatal, never stops the lineage."""
        if self.w.dry:
            return
        try:
            import sys
            run, root = run_dir(n), Path(__file__).resolve().parents[1]
            exam = root / "pack" / "exams" / f"lineage-{n}.json"
            done = set(d.get("libscan_done") or [])
            for nj in sorted(run.glob("rounds/*/night/night.json")):
                r = json.loads(nj.read_text())
                key = nj.parent.parent.name
                if key in done or not r.get("shipped") or not Path(str(r.get("library_out") or "")).is_dir():
                    continue
                (run / "libscan").mkdir(exist_ok=True)
                p = subprocess.run(["timeout", "600", sys.executable, str(root / "scripts" / "libscan.py"), "--library",
                                    r["library_out"], "--exam", str(exam), "--json", str(run / "libscan" / f"{key}.json")],
                                   capture_output=True, text=True, timeout=660)
                (run / "libscan" / f"{key}.txt").write_text(p.stdout + p.stderr)
                self.event(n, {"event": "libscan", "round": key, "library": r["library_out"], "exit": p.returncode})
                done.add(key)
            d["libscan_done"] = sorted(done)
            self.save_dj(n, d)
        except Exception as e:  # noqa: BLE001 - the scan is read-only reporting
            self.say(f"libscan for lineage {n}: {type(e).__name__}: {e}")

    def task_diversity(self, n: int, d: dict) -> None:
        """D60: when the task ledger's aggregates change (tasks/diversity-ledger.json on origin/main, merged with the
        sealed held-out supplement), one `task-diversity` event (aggregate effective numbers per axis, no task id or
        label) into the running lineage's events.jsonl, and the "Task diversity" section of lineages/FIRST-TIME.md.
        Measurement only; never fatal; a failed push is retried at the next tick."""
        if self.w.dry:
            return
        try:
            import sys
            root = str(Path(__file__).resolve().parents[1])
            if root not in sys.path:
                sys.path.insert(0, root)
            from tasks import diversity as TD
            txt = self.show_main("tasks/diversity-ledger.json")
            if not txt:
                return
            led = json.loads(txt)
            rep = TD.report(led, TD.load_sealed())
        except Exception as e:  # noqa: BLE001 - observability only
            self.say(f"task diversity for lineage {n}: {type(e).__name__}: {e}")
            return
        if d.get("task_diversity_event") != rep["sha"]:
            self.event(n, TD.event(rep))
            d["task_diversity_event"] = rep["sha"]
            self.save_dj(n, d)
        if d.get("task_diversity_md") != rep["sha"]:
            try:
                self.commit_push(f"lineages/FIRST-TIME.md: task diversity (effective number per axis; ledger aggregates "
                                 f"{rep['sha']}; D60)", lambda repo: self.write_task_diversity(repo, rep, led))
            except Blocked as e:
                self.say(f"task diversity section not pushed yet: {e}")
                return
            d["task_diversity_md"] = rep["sha"]
            self.save_dj(n, d)

    def components_ledger(self, n: int, d: dict) -> None:
        """D62: the component ledger (every candidate's components with its measured effect; aggregates only) in
        lineages/components.json and lineages/COMPONENTS.md, rebuilt when a candidate, a verdict or a screen lands
        (components_key). Built by `node pack/components.ts` from the live checkout (the code the lineage runs; it
        reads runs/ only) into the scratch checkout. Observability only, never fatal; a failed push is retried at the
        next tick. The dossier computes the same ledger itself at every draft, so a late push never delays a draft."""
        if self.w.dry or not (LIVE / "pack/components.ts").exists():
            return
        key = components_key()
        if d.get("components_key") == key:
            return
        stamp = iso(self.w.now())
        try:
            self.commit_push(f"lineages/components.json + COMPONENTS.md: the component ledger, rebuilt (D62; runs {key})",
                             lambda repo: self.write_components(repo, stamp))
        except Blocked as e:
            self.say(f"component ledger not pushed yet: {e}")
            return
        d["components_key"] = key
        self.save_dj(n, d)

    def write_components(self, repo: Path | None, stamp: str) -> list[str]:
        rel = ["lineages/components.json", "lineages/COMPONENTS.md"]
        if repo is None:
            return rel
        (repo / "lineages").mkdir(parents=True, exist_ok=True)
        r = self.w.sh(["node", str(LIVE / "pack/components.ts"), "--runs", str(RUNS), "--at", stamp,
                       "--json", str(repo / rel[0]), "--md", str(repo / rel[1])], 180, cwd=LIVE)
        if r.returncode:
            raise Blocked(f"node pack/components.ts failed: {(r.stderr or r.stdout).strip()[-300:]}")
        return rel

    @staticmethod
    def write_task_diversity(repo: Path | None, rep: dict, led: dict) -> list[str]:
        rel = "lineages/FIRST-TIME.md"
        if repo is None or not (repo / rel).exists():
            return [rel] if repo is None else []
        from tasks import diversity as TD
        p = repo / rel
        p.write_text(TD.write_section(p.read_text(), TD.section(rep, led)))
        return [rel]

    def write_ft_status(self, repo: Path | None, n: int, s: dict) -> list[str]:
        rel, ftrel = f"lineages/lineage-{n}/STATUS.md", "lineages/FIRST-TIME.md"
        if repo is None:
            return [rel, ftrel]
        o, c = "<!-- lineages.py: first-time -->", "<!-- /lineages.py: first-time -->"
        block = (f"{o}\n## First-time score F (D44; updated every generation by the driver)\n\n"
                 f"- After gen {s.get('gen')}: champion `{s.get('champion')}` F dev **{_f(s.get('f_champion')) or '-'}**; "
                 f"the seed's gen-0 F dev {_f(s.get('f_gen0')) or '-'} ({s.get('dev_tasks')} first-time-dev task(s) x R "
                 f"{s.get('R')}, {s.get('heldout_tasks')} sealed for the final). Aggregate only: no task or scenario.\n"
                 + (f"- **F_ref {_f(s['f_ref'])}** (D83: the frozen reference r1-rs 2c7c6cb5 + lineage 4's seed harness, L2 "
                    f"off, on the same first-time dev cells; {s.get('f_ref_valid')}/{s.get('f_ref_cells')} valid): F − F_ref "
                    f"{_d(s.get('f_champion'), s['f_ref']) or '-'} (champion), {_d(s.get('f_gen0'), s['f_ref']) or '-'} (seed "
                    f"gen 0). The yardstick for cross-lineage claims; never read by the core, the gate, the dossier or the "
                    f"drafter.\n" if s.get("f_ref") is not None else "")
                 + (f"- **Caveat: {s['caveat']}.** {FT_CAVEAT_READ.get(n, FT_CAVEAT_READ[3])}\n" if s.get("caveat") else "")
                 + (f"- **{s['fallback']} fallback: {s.get('fallback_note', '')}.** This lineage's first-time block "
                    f"was formed from {s.get('dev_tasks', 0) + s.get('heldout_tasks', 0)} tasks, one short of 4 (D72); "
                    f"tol_F {s.get('tol_f')}, 80 %-power MDE of F {s.get('mde80_f')} (wider than a 4-task batch).\n"
                    if s.get("fallback") else "")
                 + (_e2mod().status_block(s["era2"], ft_ref(n), s.get("era1_prev"), _e2mod().direct_ref(repo, n)) if s.get("era2") else "") + f"{c}\n")
        p = repo / rel
        cur = p.read_text() if p.exists() else f"# Lineage {n} — status\n"
        cur = (cur[:cur.index(o)] + block + cur[cur.index(c) + len(c) + 1:]) if o in cur and c in cur else \
            cur.rstrip("\n") + "\n\n" + block
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(cur)
        out = [rel]
        ft = repo / ftrel
        if ft.exists():
            ft.write_text(first_time_row(ft.read_text(), n, s))
            out.append(ftrel)
        return out

    def post_start(self, n: int, d: dict) -> None:
        """After a driver start: the archive boundary path unit and lineages/lineage-n/STATUS.md (retried until done)."""
        if not d.get("started_at") or self.w.dry:
            return
        changed = False
        if not d.get("archive_path"):
            d["archive_path"] = self.w.enable_archive_path(n)
            changed = True
        if not d.get("status_created"):
            try:
                self.commit_push(f"lineage {n} STATUS: started by the lineage driver (exam {d.get('examDigest')})",
                                 lambda repo: self.status_started(repo, n, d))
                d["status_created"] = iso(self.w.now())
                changed = True
            except Blocked as e:
                self.say(f"STATUS for lineage {n} not pushed yet: {e}")
        if changed:
            self.save_dj(n, d)

    # ---- file writers for commit_push (repo None = dry run: print only)
    def write_harness(self, repo: Path | None, files: dict) -> list[str]:
        paths = [f"jane/{f}" for f in HARNESS_FILES]
        if repo is None:
            self.say(f"  WOULD write the champion's harness into {', '.join(paths)}")
            return paths
        for f in HARNESS_FILES:
            (repo / "jane" / f).parent.mkdir(parents=True, exist_ok=True)
            (repo / "jane" / f).write_text(files[f])
        return paths

    def write_json_file(self, repo: Path | None, rel: str, obj: dict) -> list[str]:
        return self.write_text_file(repo, rel, json.dumps(obj, indent=1) + "\n")

    def write_text_file(self, repo: Path | None, rel: str, text: str) -> list[str]:
        if repo is None:
            self.say(f"  WOULD write {rel}:\n" + "\n".join("    | " + ln for ln in text.splitlines()[:90]))
            return [rel]
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
        return [rel]

    def status_ended(self, repo: Path | None, m: int, ended: dict) -> list[str]:
        rel = f"lineages/lineage-{m}/STATUS.md"
        mark = f"<!-- lineages.py: lineage-{m} ended -->"
        promos = ended.get("promotions") or []
        pr = ", ".join(f"gen {p.get('gen')} `{p.get('id')}` \"{p.get('label', '')}\"" for p in promos) or "none"
        fts = ended.get("first_time")
        ftmd = (repo / "lineages" / "FIRST-TIME.md") if repo is not None else None
        ftline = ""
        if fts:   # D44: the lineage summary leads with F and the trend line
            table = first_time_row(ftmd.read_text(), m, fts) if ftmd is not None and ftmd.exists() else ""
            hi = (fts.get("heldout_incomplete") or {}).get("first_time")
            ho = (f"{hi} (final run once; no F level)" if hi else ft_withheld(fts) or _f(fts.get("f_heldout"))
                  or "not scored (no final)")
            if fts.get("f_heldout") is not None and not hi:
                ho += f" vs the seed {_f(fts.get('f_heldout_seed'))}"
            ftline = (f"- **First-time score F** (tasks Jane never saw before; L2 off): held-out {ho}; dev: seed gen 0 "
                      f"{_f(fts.get('f_gen0')) or '-'}, final champion {_f(fts.get('f_champion')) or '-'} "
                      f"({fts.get('dev_tasks')} dev / {fts.get('heldout_tasks')} held-out task(s), R {fts.get('R')}). "
                      + (f"F_ref (D83 frozen reference, same dev cells) {_f(fts['f_ref'])}: F − F_ref "
                         f"{_d(fts.get('f_champion'), fts['f_ref']) or '-'}. " if fts.get("f_ref") is not None else "")
                      + (f"**Caveat: {fts['caveat']}.** " if fts.get("caveat") else "")
                      + f"{trend_line(table) if table else ''}\n"
                      + (_e2mod().final_line(fts["era2_final"]) if fts.get("era2_final") else ""))
        text = (f"\n## Ended — {human(self.w.now())}: {'ADOPTED' if ended.get('adopted') else 'not adopted'}\n\n{mark}\n"
                f"Recorded by the lineage driver (`scripts/lineages.py`, checkout `{ended.get('checkout')}`).\n\n"
                + ftline +
                f"- **Stop**: `{ended.get('reason')}` after gen {ended.get('gen')}.\n"
                f"- **Promotions**: {pr}.\n- **Final**: {ended.get('final')}.\n"
                + sealed_integrity_line(ended.get("sealed_integrity"))
                + sealed_completion_line(ended.get("sealed_completion")) +
                f"- **Next**: lineage {m + 1}, frozen and started by the driver.\n")
        if repo is None:
            self.say(f"  WOULD append to {rel}:" + "".join("\n    | " + ln for ln in text.splitlines()))
            return [rel]
        p = repo / rel
        cur = p.read_text() if p.exists() else f"# Lineage {m} — status\n"
        if mark not in cur:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(cur.rstrip("\n") + "\n" + text)
        if fts and ftmd is not None and ftmd.exists():
            ftmd.write_text(first_time_row(ftmd.read_text(), m, fts))
            return [rel, "lineages/FIRST-TIME.md"]
        return [rel]

    def status_started(self, repo: Path | None, n: int, d: dict) -> list[str]:
        rel = f"lineages/lineage-{n}/STATUS.md"
        if repo is None:
            return [rel]
        p = repo / rel
        if p.exists() and "lineages.py" in p.read_text():
            return [rel]
        dg = d.get("examDigest", "?")
        vd = jload(repo / f"vault/digests/lineage-{n}.json", {}) or {}
        tk = jload(repo / f"vault/digests/lineage-{n}.tokens.json", {}) or {}
        rule = run_dir(n) / "ADOPTION-RULE.md"
        rsha = hashlib.sha256(rule.read_bytes()).hexdigest()[:16] if rule.exists() else "?"
        rat = iso(rule.stat().st_mtime) if rule.exists() else "?"
        seed = d.get("seed") or {}
        prev = d.get("previous", n - 1)
        em = jload(repo / f"pack/exams/lineage-{prev}.json") or {}
        en = jload(repo / f"pack/exams/lineage-{n}.json") or {}
        diff = "; ".join(exam_diff(em, en)) or "none (same instrument and seeds; fresh Vault draw)"
        text = (f"# Lineage {n} — status\n\n"
                f"Started {human(parse_iso(d['started_at']))} "
                f"by the lineage driver (`scripts/lineages.py`) from checkout `{d.get('checkout')}` @ `{d.get('commit')}` "
                f"(unit `jane-lineage-{n}`, run dir `{run_dir(n)}`).\n"
                f"`scripts/lineage.sh {' '.join(d.get('start_argv', []))}`.\n\n| | |\n|---|---|\n"
                f"| Exam | `{dg}` (`pack/exams/lineage-{n}.json`) |\n"
                f"| Vault | {len(tk.get('tokens', []))} held-out tokens × {tk.get('reps', '?')} reps, sealed "
                f"(`{str(vd.get('plaintext_sha256', ''))[:16]}/{str(vd.get('ciphertext_sha256', ''))[:16]}`) |\n"
                f"| Rule | `ADOPTION-RULE.md` sha256 `{rsha}…`, registered {rat} |\n"
                f"| Seed | {seed.get('desc', 'jane/ + the base library')} |\n"
                f"| Changes from lineage {prev} | {diff} |\n")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text if not p.exists() else p.read_text().rstrip("\n") + "\n\n" + text)
        return [rel]


NO_MAX_USD = "none (D101: no budget)"   # fills an old template's {{MAX_USD}} placeholder (scripts/freeze.sh)


def od_on(plan: dict) -> bool:
    """D64 on-demand fill is on in a capacity.json: its `od_regions` (written with the pre-registered `on_demand`
    block), or an old plan's `usd_h_cap_extra` > 0. The $/h figure is no cap any more (D101)."""
    return bool(plan.get("od_regions")) or float(plan.get("usd_h_cap_extra") or 0) > 0


CAP_EVENT_FIELDS = ("campaign", "planned_lanes", "lanes_needed", "lanes_per_night", "lanes_per_night_min",
                    "nights_in_flight", "nights_max", "achievable_spot_lanes", "mujoco_lanes_needed",
                    "lanes_target", "lanes_spot", "lanes_on_demand", "usd_h_cap_extra", "usd_h_on_demand")


def _capacity_plan():
    """scripts/capacity_plan.py (D63), loaded by path: the driver runs as a script and in tests by file path."""
    import importlib.util  # noqa: PLC0415

    spec_ = importlib.util.spec_from_file_location("jh_capacity_plan", Path(__file__).resolve().parent / "capacity_plan.py")
    mod = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(mod)
    return mod


def fconfig_lanes(itype: str) -> int:
    """Lanes per box of an instance type: fleet/config.py lanes_for (this checkout's fleet package, loaded by path as
    _capacity_plan is); 4 if it cannot be read (a kind restore then asks for at least one box)."""
    try:
        import sys  # noqa: PLC0415

        root = Path(__file__).resolve().parent.parent
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from fleet import config as fc  # noqa: PLC0415
        return max(1, int(fc.lanes_for(itype)))
    except Exception:  # noqa: BLE001
        return 4


def final_summary(final: dict) -> str:
    fi = (final.get("finalIncomplete") or {}).get("label")   # R2-AS4-S1: the apparatus label leads, never a level
    crit = {**({"final_incomplete": {"pass": False, "detail": fi}} if fi else {}), **(final.get("criteria") or {})}
    parts = [f"{k} {'ok' if v.get('pass') else 'FAIL'} ({v.get('detail', '')})" for k, v in crit.items()]
    return f"{'ADOPTED' if final.get('adopt') else 'not adopted'} by the final: " + "; ".join(parts)


# R2-FA3-7-A2 fallback B (the same marker as stage/l14static.py; this file imports no stage module): a static-only
# exam's final is labelled in ended.json and its final line; an exam without the exact marker is unchanged.
DYN_DROPPED_KEY, DYN_DROPPED_VALUE = "dynamics_dropped", "R2-FA3-7-A2 fallback B"
STATIC_ONLY_FINAL_LABEL = "sealed static final, dynamics not run"


def final_scope_label(exam: dict | None) -> str | None:
    ex = exam if isinstance(exam, dict) else {}
    if ex.get(DYN_DROPPED_KEY) == DYN_DROPPED_VALUE and "dynamics" not in ex:
        return STATIC_ONLY_FINAL_LABEL
    return None


# ------------------------------------------------------------------------------------------------ CLI
def self_sha() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["run", "tick", "status", "end", "refreeze", "archive-check"])
    ap.add_argument("n", nargs="?", type=int)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--assume")
    ap.add_argument("--reason")
    ap.add_argument("--why")
    ap.add_argument("--tag")
    a = ap.parse_args(argv)
    if a.cmd == "refreeze":
        if a.n is None or not (a.why or "").strip():
            ap.error("refreeze N --why TEXT [--tag T] [--dry-run]")
        if a.tag and not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", a.tag):
            ap.error("--tag: letters, digits, . _ - only")
        return Driver(World(dry=a.dry_run)).refreeze(a.n, a.why, a.tag)
    if a.cmd == "archive-check":   # jh-archive-gate: read-only; scripts/freeze.sh runs it before freezing lineage M+1
        if a.n is None:
            ap.error("archive-check M")
        ok, why, _ = Driver(World(dry=True, out=lambda m: None)).archive_verdict(a.n)
        print(f"lineage {a.n}'s archive: {why}" if ok else f"lineage {a.n}'s archive: NOT verified: {why}")
        return 0 if ok else 4
    if a.assume and not a.dry_run:
        ap.error("--assume needs --dry-run")
    if a.cmd == "status":
        print((DRIVER_DIR / "LAST.md").read_text() if (DRIVER_DIR / "LAST.md").exists() else "(no LAST.md yet)")
        kind, n = active_lineage()
        print(f"{kind} lineage {n}")
        if n is not None and (run_dir(n) / "driver.json").exists():
            print((run_dir(n) / "driver.json").read_text())
        return 0
    if a.cmd == "end":
        if a.n is None or not a.reason:
            ap.error("end N --reason TEXT")
        (run_dir(a.n) / "END-REQUEST").write_text(a.reason + "\n")
        print(f"wrote {run_dir(a.n) / 'END-REQUEST'}; the driver ends lineage {a.n} once its unit is inactive")
        return 0
    if a.cmd == "tick":
        if not a.dry_run:
            DRIVER_DIR.mkdir(parents=True, exist_ok=True)
        w = World(dry=a.dry_run)
        drv = Driver(w, assume=a.assume)
        if a.dry_run:
            print(f"dry run {iso(time.time())}: runs {RUNS}, live {LIVE}, scratch {SCRATCH}"
                  + (f", assuming '{a.assume}'" if a.assume else ""))
            drv.tick()
            return 0
        with tick_lock(wait_s=120) as got:
            if not got:
                print(f"the tick lock {DRIVER_DIR / 'tick.lock'} is busy (a tick or a refreeze): nothing done")
                return 1
            drv.tick()
        return 0
    DRIVER_DIR.mkdir(parents=True, exist_ok=True)
    w = World()
    drv = Driver(w)
    me, last_update = self_sha(), time.time()
    while True:
        try:
            with tick_lock() as got:   # a `refreeze` holds it: this tick is skipped
                sleep = drv.tick() if got else POLL_S
        except Exception as e:  # noqa: BLE001 - the loop never dies on one bad tick; systemd restarts it if it does
            sleep = POLL_S
            w.append(DRIVER_DIR / "driver.log", f"{iso(time.time())} tick error: {type(e).__name__}: {e}\n")
            try:
                drv.last_md("driver error (see driver.log)", blocked=f"driver error: {type(e).__name__}: {e}")
            except Exception:  # noqa: BLE001
                pass
        if time.time() - last_update > SELF_UPDATE_S:   # a newer driver on main: exit, systemd restarts it
            last_update = time.time()
            if Path(__file__).resolve().is_relative_to(SCRATCH.resolve()):
                try:
                    drv.scratch_sync()
                except Blocked:
                    pass
            if self_sha() != me:
                w.append(DRIVER_DIR / "driver.log", f"{iso(time.time())} lineages.py changed on main: restarting\n")
                return 0
        time.sleep(sleep)


if __name__ == "__main__":
    raise SystemExit(main())
