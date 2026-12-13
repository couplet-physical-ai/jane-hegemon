#!/usr/bin/env python3
"""One whole generation, offline, on a new exam and seed, before any freeze (D106 boundary rule).

    python3 scripts/rehearse.py --exam pack/exams/lineage-N.json --seed-harness DIR --seed-library DIR \
        --out /data/jane-hegemon/scratch/rehearse-lN-<ts> [--boxes i-a:4,i-b:2 | --book N] [--lanes-campaign C] \
        [--lab-commit SHA] [--cap 24] [--night-min 25] [--carry FILE] [--champion-repeat] [--stage S ...] [--resume]

A REAL, SMALL generation 0 and the start of generation 1, through the lineage's own code paths: the hegemon core
(`cli.ts run --pack pack --domain harness`, JH_EXAM = the exam under test, --out OUT/run, --generations 1
--candidates 1, the Bedrock drafter), the pack, stage.round (day, Jane's real night, dev L2 off/on, guard), the lanes
and the night driver. What is shrunk is said in the table, never silently:
- every lane arm runs a coverage subset (stage/rehearsecap.py, JH_REHEARSE_CAP): one cell per task, profile (reg/hard:
  touch faults ride on hard cells), condition family and part (known / graduated / first-time), then more groups up to
  --cap cells; the core expects the capped counts (pack.ts rehearseExpected);
- the night's wall cap is at most --night-min minutes (JH_REHEARSE_NIGHT_MIN);
- only the lanes booked through scripts/era2_box.py (JH_REHEARSE_BOXES), never jh-l1 / jh-night / jh-mj / jh-parity;
- --lab-commit SHA: the lanes run that lab tree instead of the exam's (only when no spare box holds the exam's lab;
  the table's first line says so and no score of the run is the lineage's);
- the in-round conformance gate is off (its repair re-stages boxes; shared boxes are not ours to re-stage): the same
  check (host rows + box probe, read-only) runs here at gen 0 and again after gen 1's day shift started.
Never: the Vault, a held-out release, a sealed path, runs/, driver/. The knobs refuse to act on a lineage run dir.

Stages: preflight, required, conformance-g0, usetime, refarm, core (gen0-day, gen0-night, gen0-dev, gen0-guard,
gen0-state, gen1-required, gen1-draft, gen1-day-start), pack-side, conformance-g1. `--stage NAME` runs only those
(e.g. `--stage required conformance-g0 usetime --repo <a checkout>` checks an older checkout's code statically).
Exit 1 if any stage raised, was skipped without a reason or produced an empty result.

`--resume --redo-gen1` (jh-l12-rehearse, Nov 29): generation 1 again on a finished generation 0, with the exam and
checkout given now (the written exam, a branch the gen-1 path needs), without re-running generation 0. The core is one
process (gen 0 then gen 1), so its gen-1 rows cannot be resumed one by one, and the core refuses a changed exam digest
('exam drift'). So: gen 1's dirs (gens/gen-1, rounds/g1-*, evals/g1-*) move to OUT/run/_redo-<ts>/, state.json is
backed up there and re-pinned to the new exam's (capped) digest, the rows required / core / gen1-* / pack-side /
conformance-g1 are dropped, and the core resumes from state.json (gen 0 is never re-run) to draft gen 1 and start its
day. Only while state.json is still at gen 0 (no gen-1 verdict). The `redo-gen1` row lists every exam path that
differs from OUT/exam-gen0.json (the exam gen 0 ran on, copied at the first preflight): it FAILS when a path other than
REDO_GEN1_ONLY differs, because gen 0 may read it (re-run gen 0 or rule it); it never hides the difference.
`--redo-allow PATH` (repeatable; an operator's instruction, e.g. night.clock_lines added after gen 0's night ran) lets
that path differ: the row names it "allowed by instruction: gen 0 ran without it". `--redo-allow PATH=WHY` (jh-l12-rehearse-
written, Nov 29) names the limit in the operator's words instead ("LIMITS by instruction: PATH: WHY"). First-time task ids
in the diff's paths are masked (first_time.tasks.<first-time task>), and a candidate-queue.json an earlier gen 1 wrote
(its gen >= 1) is set aside with gen 1's dirs (the drafter's deferred draft of that attempt does not exist any more).

`--gen1-night` (jh-l12-rehearse, Nov 29; the overseer: lineage 12's gen-1 rehearsal must cover a night, night.clock_lines):
the core runs on past gen 1's day start through the drafted candidate's day (capped) and its night, and stops once that
night's night.json is written; the `gen1-night` row carries the night's result and the clock lines' evidence (the
README's end block and the first `rehearse` line with "(now HH:MM, NN min left)", task and order ids masked).

`--stop-after-nights` (R2-FA4-A2, Gate 5 "train cells only"): gen 0's round runs its day shift and its nights (with
the nights' own rehearsals) and stops BEFORE the gen-0 dev / guard arms and the gen-1 draft: the core runs with
JH_REHEARSE_STOP_AFTER_NIGHTS=1 (stage/rehearsecap.py), and stage.round, once every night has ended, writes
rounds/<seed>/stopped-after-nights.json and exits with its stop code (no early dev, no speculative pair, no guard; the
core then records no gen 0 and drafts nothing). Once the marker exists the poll waits, bounded (STOP_EXIT_WAIT_S), for
the core to exit by itself. Rows: gen0-day, gen0-night; gen0-nights (the night count expected from the settings,
--nights and the exam, never the marker's: each of rounds/<seed>, <seed>.n1, ... has a valid night.json);
stop-forbidden-arms (no dev / guard / gen-1 artefact or arm event exists, on its own); stop-after-nights (the marker is
the expected one, the core exited by itself and core.log shows `stage.round round exited 86` for the seed round, and
nothing forbidden exists); core (all of these, no other error); gen0-dev-off, gen0-dev-on, gen0-guard,
gen0-state, gen1-*, pack-side and conformance-g1 are SKIPPED with that reason. Not with --gen1-night or --redo-gen1.
Unset: everything above, exactly as before.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
_SIB = HERE.parent / "hegemon" / "core" / "cli.ts"   # the sibling workspace (scripts/setup-workspace.sh)
CORE = Path(os.environ.get("HEGEMON_CORE") or (_SIB if _SIB.is_file() else Path.home() / "src/hegemon/core/cli.ts"))
JH = Path("/data/jane-hegemon")
FORBIDDEN = (JH / "vault", JH / "sealed", JH / "runs", JH / "driver")
LAB_KEYS = ("READY.json lab_commit", "lab tree REVISION", "running episodes' lab", "lineage lanes' lab",
            "lab_commit (stage.exam.lab_commit, frozen)", "round job lab_commit", "compiled job lab_commit",
            "night runtime lab_commit (night.sandbox)")
ALL = ["preflight", "required", "conformance-g0", "usetime", "refarm", "core", "night-gate", "pack-side", "conformance-g1"]
# --redo-gen1: exam keys generation 0 never reads (a difference in any other path fails the redo-gen1 row):
# required_candidate (pack requiredCandidateLoad / requiredFrozen: only at its gen), era2_step (read only by that check
# and by the driver's end rule at gen end_after_gen's verdict: scripts/era2.py step_rule, lineages.py)
STOP_AFTER_NIGHTS_RC = 86                  # stage/rehearsecap.py STOP_AFTER_NIGHTS_RC (stage.round's planned stop)
STOP_MARKER = "stopped-after-nights.json"  # stage/rehearsecap.py STOP_MARKER, in rounds/<seed>/
STOP_EXIT_WAIT_S = 600                     # --stop-after-nights: the core must exit within this after the marker
REDO_GEN1_ONLY = ("_doc", "required_candidate", "era2_step")
REDO_GEN1_ROWS = ("required", "core", "gen1-required", "gen1-draft", "gen1-day-start", "gen1-night", "pack-side",
                  "conformance-g1")
CLOCK_LINE = re.compile(r"[^\n\"]*\(?now \d\d:\d\d, \d+ min left\)?[^\n\"]*")
MASK = (re.compile(r"\bT\d{3,4}\b"), re.compile(r"\bWO-[A-Za-z0-9]{1,6}\b"), re.compile(r"\b\d{6}-[0-9a-f]{6}\b"))


def masked(s: str) -> str:
    """Task ids, work-order ids and rehearsal ids out of a quoted line (counts only in the report)."""
    for rx, rpl in zip(MASK, ("T###", "WO-####", "<rehearsal>")):
        s = rx.sub(rpl, s)
    return s


def clock_evidence(night_dir: Path) -> dict:
    """night.clock_lines in a finished (or running) night: the README's end block (from 'The night ends at' to the end)
    and the first line the `rehearse` client printed with the clock clause (phi.jsonl tool results), masked."""
    out = {"readme_end": None, "status_line": None, "clock_lines_seen": 0}
    rd = night_dir / "workspace" / "README.md"
    if rd.exists():
        txt = rd.read_text(errors="replace")
        i = txt.find("The night ends at")
        out["readme_end"] = masked(txt[i:].strip()) if i >= 0 else None
    pj = night_dir / "phi.jsonl"
    if pj.exists():
        raw = pj.read_text(errors="replace").replace("\\n", "\n")
        hits = CLOCK_LINE.findall(raw)
        out["clock_lines_seen"] = len(hits)
        pick = next((h for h in hits if "status" in h or "waiting" in h or "no answer" in h), hits[0] if hits else None)
        out["status_line"] = masked(pick.strip()) if pick else None
    return out


def exam_diff(a, b, path: str = "") -> list[str]:
    """Dotted paths where two exam documents differ (added, removed or changed), dicts recursed, lists compared whole."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            p = f"{path}.{k}" if path else str(k)
            if k not in a:
                out.append(f"{p} (added)")
            elif k not in b:
                out.append(f"{p} (removed)")
            else:
                out += exam_diff(a[k], b[k], p)
        return out
    return [] if a == b else [path or "(root)"]


def ft_mask(path: str) -> str:
    """An exam_diff path with the first-time task id masked (first-time ids are never printed)."""
    parts = path.split(".")
    if len(parts) >= 3 and parts[0] == "first_time" and parts[1] == "tasks":
        rest = parts[2].split(" ", 1)
        parts[2] = "<first-time task>" + (" " + rest[1] if len(rest) > 1 else "")
    return ".".join(parts)


def tested_g1_night(run: Path) -> Path | None:
    """--gen1-night: the night dir of generation 1's TESTED candidate (candidate-queue.json "tested", else the first
    g1 round that is not the null candidate). jh-l12-rehearse-written (Nov 29): the stop keyed on the first night.json
    of any g1 round; the null candidate's night (Jane kept r5 in 4 min, no rehearsal) stopped the core and killed the
    tested candidate's night 4 min in. The null's night never stops the core now."""
    q = run / "candidate-queue.json"
    try:
        tested = [str(t) for t in ((json.loads(q.read_text()) or {}).get("tested") or [])] if q.exists() else []
    except (ValueError, OSError):
        tested = []
    for t in tested:
        if (run / "rounds" / t).is_dir():
            return run / "rounds" / t / "night"
    xs = [p for p in sorted(run.glob("rounds/g1-*")) if p.is_dir() and "." not in p.name
          and not (p / "null-candidate.json").exists()]
    return xs[0] / "night" if xs else None


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def say(msg: str) -> None:
    print(f"{now()} rehearse: {msg}", flush=True)


def under(p: Path, root: Path) -> bool:
    try:
        Path(p).resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def lineages_mod():
    """scripts/lineages.py's checklist snippets (REQUIRED_JS, CONFORMANCE_PY, USETIME_PY), read from THIS tool's repo,
    so an older checkout is checked with today's checklist against its own code."""
    spec = importlib.util.spec_from_file_location("jh_lineages_ro", HERE / "scripts" / "lineages.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Table:
    def __init__(self, out: Path):
        self.path = out / "stages.json"
        self.rows: list[dict] = json.loads(self.path.read_text()) if self.path.exists() else []

    def get(self, stage: str) -> dict | None:
        return next((r for r in self.rows if r["stage"] == stage), None)

    def put(self, stage: str, how: str, result: str, seconds: float, ok: bool | None, detail: dict | None = None) -> dict:
        r = {"stage": stage, "how": how, "result": result, "seconds": round(seconds, 1), "ok": ok, "at": now(),
             **({"detail": detail} if detail else {})}
        self.rows = [x for x in self.rows if x["stage"] != stage] + [r]
        self.path.write_text(json.dumps(self.rows, indent=1, default=str) + "\n")
        mark = {True: "ok", False: "FAIL", None: "skipped"}[ok]
        say(f"[{mark}] {stage}: {how} | {result} | {r['seconds']} s")
        return r


class Rehearsal:
    def __init__(self, a):
        self.a = a
        self.repo = Path(a.repo).resolve()
        self.out = Path(a.out).resolve()
        self.run = self.out / "run"
        self.exam_path = (self.repo / a.exam).resolve() if not Path(a.exam).is_absolute() else Path(a.exam)
        self.exam = json.loads(self.exam_path.read_text())
        self.n = int(m.group(1)) if (m := re.search(r"lineage-(\d+)\.json$", self.exam_path.name)) else None
        self.lab = str(self.exam.get("lab_commit") or "")
        self.sub = a.lab_commit if a.lab_commit and a.lab_commit != self.lab else None
        self.table = Table(self.out) if self.out.exists() else None
        self.boxes: dict[str, int] = {}
        self.bookings: list[str] = []
        self.holders: dict[str, int] = {}
        self._last_hold_out = ""
        self.campaigns: set[str] = set()
        self.since = ""   # --redo-gen1: gen-1 events count only from this ISO time on (the first attempt's stay in the log)

    # ------------------------------------------------------------------------------------------------ helpers
    def sh(self, argv, timeout, cwd=None, env=None, check=False) -> subprocess.CompletedProcess:
        e = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2",
             "MKL_NUM_THREADS": "2", "NUMEXPR_NUM_THREADS": "2", **(env or {})}
        r = subprocess.run(["timeout", str(int(timeout)), *map(str, argv)], cwd=str(cwd or self.repo), env=e,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if check and r.returncode:
            raise RuntimeError(f"{argv[0]} rc {r.returncode}: {(r.stderr or r.stdout)[-400:]}")
        return r

    def farm(self) -> Path:
        """jh -> the checkout under test, hegemon -> the core: the pack imports ../../hegemon/core."""
        f = self.out / "farm"
        f.mkdir(parents=True, exist_ok=True)
        for name, target in (("jh", self.repo), ("hegemon", CORE.resolve().parent.parent)):
            p = f / name
            if p.is_symlink() and p.resolve() != target.resolve():
                p.unlink()
            if not os.path.lexists(p):  # a dangling link to an absent target (no core here) is already the right link
                p.symlink_to(target)
        return f

    def libs_farm(self) -> Path:
        """OUT/libs: every entry of /data/jane-hegemon/libs as a symlink (seeds, start-library packages, jl-touch grafts
        are read exactly as the lineage reads them; a farm without them hid the D104 start library: 'its package is
        missing'), except rounds/, a real dir: the rehearsal's night library outs stay in scratch."""
        src, d = JH / "libs", self.out / "libs"
        (d / "rounds").mkdir(parents=True, exist_ok=True)
        for p in src.iterdir():
            q = d / p.name
            if p.name != "rounds" and not q.exists() and not q.is_symlink():
                q.symlink_to(p)
        return d

    def py_env(self) -> dict:
        env = {"JH_EXAM": str(self.exam_path), "PYTHONPATH": str(self.repo), "JH_REHEARSE_OUT": str(self.out),
               "JH_DRIVER_DIR": str(self.out / "driver"), "JH_LIBS": str(self.out / "libs"),
               "JH_REFERENCE_RESULTS": str(self.out / "refarm" / "results"),
               "JH_REFERENCE_WORK": str(self.out / "refarm" / "work"), "JH_MODELS_ROOT": str(self.out / "models"),
               **({"JH_REHEARSE_LINEAGE": str(self.n)} if self.n is not None else {})}
        if self.lab:
            env["JH_LAB_COMMIT"] = self.lab
        env["JH_BASE_LIBRARY"] = str(self.out / "seed-library")
        env["JH_SEED_HARNESS"] = str(self.out / "seed-harness")
        env["JH_SRC_REF"] = self.src_ref()
        if (self.out / "cell-isolation.json").is_file():   # the lineage's episode sandbox + stripped text, on this exam
            env["JH_CELL_ISOLATION_FILE"] = str(self.out / "cell-isolation.json")
        return env

    def src_ref(self) -> str:
        """The box bundle's commit for every process of the run (core, F_ref, conformance), as a lineage pins its own
        (docs: the box bundle is pinned to the lineage's commit): the checkout's HEAD when the rehearsal first ran,
        kept in OUT/src-ref so a resumed rehearsal never mixes bundles."""
        p = self.out / "src-ref"
        if p.exists():
            return p.read_text().strip()
        ref = self.sh(["git", "rev-parse", "HEAD"], 30).stdout.strip()
        if self.out.exists() and ref:
            p.write_text(ref + "\n")
        return ref

    def lane_env(self) -> dict:
        own = self.a.lanes_campaign and not self.boxes   # an own campaign (jh-era2-rehearse): its boxes, all lanes,
        env = {"JH_REHEARSE_CAP": str(self.a.cap),     # stage.lanes prepares them to the job's lab (never a shared box)
               **({} if own else {"JH_REHEARSE_BOXES": f"@{self.out / 'boxes.json'}"}),
               "JH_LANE_CAMPAIGNS": ",".join(sorted(self.campaigns)), "JH_TRAIN_CAMPAIGNS": ",".join(sorted(self.campaigns)),
               "JH_REHEARSE_NIGHT_MIN": str(self.a.night_min), "JH_REHEARSE_NIGHTS": str(self.a.nights)}
        if self.sub:
            env["JH_REHEARSE_LAB_COMMIT"] = self.sub
        return {**env, **self.cap_env()}

    def coverage_lines(self) -> list[str]:
        """Every arm's coverage minimum (stage/rehearsecap.py coverage: task, profile, condition family, part of the arm's
        full cell list, + task x condition for the --cover condition arms), one line per round / arm."""
        try:
            r = self.sh(["python3", "-m", "stage.rehearsecap", "coverage", str(self.run)], 300,
                        env={**self.py_env(), **self.cap_env()})
            cov = json.loads((r.stdout or "").strip().splitlines()[-1])
        except Exception as e:  # noqa: BLE001 - the table is written anyway; the line says why coverage is missing
            return ["", f"coverage: not computed ({type(e).__name__}: {str(e)[:200]})"]
        return self.render_coverage(cov)

    @staticmethod
    def render_coverage(cov: dict) -> list[str]:
        if not cov:
            return []
        out = ["", "| round / arm | cells (capped / full) | covered | missing |", "|---|---|---|---|"]
        for k, v in cov.items():
            miss = "; ".join(f"{g}: {len(m)}" for g, m in (v.get("missing") or {}).items()) or "none"
            out.append(f"| {k} | {v['capped_cells']} / {v['full_cells']} ({v['source']}) | "
                       f"{', '.join(f'{g} {n}' for g, n in v['covered'].items())} | {miss} |")
        return out

    def box_lines(self) -> list[str]:
        """Which boxes ran which arm (the scored cells' shift-scored events: the core's run and F_ref's work dirs; a
        night's rehearsal legs are the rehearse-* arms), one line per generation / arm: box name x cells."""
        seen: dict[tuple, dict] = {}
        names: dict[str, str] = {}
        try:   # a row with only the box id (a night's rehearsal legs) -> its name
            names = {b["id"]: b.get("name") or b["id"] for b in json.loads((JH / "fleet" / "status.json").read_text()).get("boxes") or []}
        except (OSError, ValueError, KeyError):
            pass
        for ev in [self.run / "events.jsonl", *sorted((self.out / "refarm" / "work").glob("*/events.jsonl"))]:
            if not ev.exists():
                continue
            for line in ev.read_text(errors="replace").splitlines():
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("event") != "shift-scored":
                    continue
                arm = str(e.get("arm") or e.get("phase") or "?")
                arm = re.sub(r"-[0-9a-f]{8}-(old|new)$", r" (night rehearsal leg \1)", arm)
                k = (f"gen {e.get('gen', '?')}" if "refarm" not in str(ev) else "F_ref", str(e.get("candidate") or ""), arm)
                b = seen.setdefault(k, {})
                n = str(e.get("box_name") or names.get(str(e.get("box"))) or e.get("box") or "?")
                b[n] = b.get(n, 0) + 1
        if not seen:
            return []
        out = ["", "| generation | candidate | arm | boxes (cells) |", "|---|---|---|---|"]
        for (g, c, a), b in sorted(seen.items()):
            out.append(f"| {g} | {c} | {a} | {', '.join(f'{n} x{v}' for n, v in sorted(b.items()))} |")
        return out

    def kind_subs(self) -> dict:
        v = getattr(self.a, "kind_sub", None) or ""
        return {k.strip(): s.strip() for k, _, s in (x.partition(":") for x in v.split(",") if x.strip())}

    def cap_env(self) -> dict:
        """The knobs that change the core's expected counts and so the capped exam digest (pack rehearseExpected), plus
        the kind substitution: --cap, --cover condition (D111 rule 4 arms), --kind-sub K:S."""
        return {"JH_REHEARSE_CAP": str(self.a.cap),
                **({"JH_REHEARSE_COVER": self.a.cover} if getattr(self.a, "cover", None) else {}),
                **({"JH_REHEARSE_KIND_SUB": self.a.kind_sub} if getattr(self.a, "kind_sub", None) else {})}

    # ------------------------------------------------------------------------------------------------ stages
    def preflight(self) -> None:
        t0 = time.time()
        for what, p in (("--out", self.out), ("--seed-harness", Path(self.a.seed_harness)),
                        ("--seed-library", Path(self.a.seed_library)), ("--exam", self.exam_path)):
            for bad in (JH / "vault", JH / "sealed"):
                if under(p, bad):
                    raise SystemExit(f"refused: {what} {p} is under {bad} (a rehearsal never reads the Vault or a sealed path)")
        for bad in FORBIDDEN:
            if under(self.out, bad):
                raise SystemExit(f"refused: --out {self.out} is under {bad}")
        if self.exam.get("heldout_tokens_file") and "vault" in str(self.exam.get("heldout_tokens_file")):
            pass   # the tokens file is only a name in the exam; the rehearsal never releases held-out cells
        self.out.mkdir(parents=True, exist_ok=True)
        self.table = self.table or Table(self.out)
        marker = self.out / "REHEARSAL.json"
        if not marker.exists():
            marker.write_text(json.dumps({"exam": str(self.exam_path), "lab_commit": self.lab, "substituted": self.sub,
                                          "seed_harness": self.a.seed_harness, "seed_library": self.a.seed_library,
                                          "repo": str(self.repo), "started": now(), "by": "scripts/rehearse.py"},
                                         indent=1) + "\n")
        for name, src in (("seed-harness", Path(self.a.seed_harness)), ("seed-library", Path(self.a.seed_library))):
            dst = self.out / name
            if not dst.exists():
                shutil.copytree(src, dst, symlinks=True)
        if not (self.out / "exam-gen0.json").exists():   # the exam generation 0 runs on (--redo-gen1 diffs against it)
            shutil.copy2(self.exam_path, self.out / "exam-gen0.json")
        sl = Path(self.a.seed_library).parent / "seed-library.json"   # the record the pack's ancestry reader follows
        self.run.mkdir(parents=True, exist_ok=True)
        for d in (self.run, self.out):
            if sl.exists() and not (d / "seed-library.json").exists():
                rec = json.loads(sl.read_text())
                (d / "seed-library.json").write_text(json.dumps(rec, indent=1) + "\n")
        if not (self.run / "seed-library").exists():
            (self.run / "seed-library").symlink_to(self.out / "seed-library")
        (self.out / "driver").mkdir(exist_ok=True)
        live = JH / "driver"   # read-only: the operator files the lineage itself will read at generation 1
        if not self.a.no_live_operator_files and self.n is not None:
            for name in (f"carry-candidates-lineage-{self.n}.json", f"champion-repeat-lineage-{self.n}.json"):
                if (live / name).is_file() and not (self.out / "driver" / name).exists():
                    shutil.copy2(live / name, self.out / "driver" / name)
        self.cell_isolation()
        if self.a.carry:
            shutil.copy2(self.a.carry, self.out / "driver" / f"carry-candidates-lineage-{self.n}.json")
        if self.a.champion_repeat:
            (self.out / "driver" / f"champion-repeat-lineage-{self.n}.json").write_text(
                json.dumps({"from_gen": 1, "why": "rehearsal: D105 champion repeat"}) + "\n")
        farm = self.farm()
        self.libs_farm()
        dig = {}
        for k, extra in (("exam", {}), ("rehearsal", self.cap_env())):
            r = self.sh(["node", "--preserve-symlinks", "--preserve-symlinks-main", farm / "hegemon/core/cli.ts",
                         "domains", "--pack", farm / "jh/pack"], 180, cwd=farm / "jh",
                        env={**self.py_env(), **extra})
            dig[k] = (r.stdout.strip().splitlines() or [f"rc {r.returncode} {r.stderr[-200:]}"])[0]
        ok = all("exam " in v for v in dig.values())
        dig["operator_files"] = sorted(p.name for p in (self.out / "driver").glob("*.json"))
        dirty = self.sh(["git", "status", "--porcelain", "--untracked-files=no"], 30).stdout.strip()
        dig["src_ref"] = self.src_ref() + (" (checkout DIRTY: the boxes run this commit's bundle, the devbox the "
                                           "working tree)" if dirty else "")
        sub = (f"lab substituted {self.sub} for {self.lab}: pipeline faults caught, physics and scores not lineage "
               f"{self.n}'s; " if self.sub else "")
        self.table.put("preflight", f"{sub}marker, scratch seed copies, no Vault/sealed/runs path",
                       f"{dig['exam']} | rehearsal (capped counts): {dig['rehearsal']} | box bundle at {dig['src_ref']} | "
                       f"operator files {dig['operator_files'] or 'none'}",
                       time.time() - t0, ok, dig)

    def cell_isolation(self, live: Path | None = None) -> dict | None:
        """The operator file fleet/cell-isolation.json (episode sandbox bwrap, stripped task text: D108 r11b, D132 r5) is
        keyed by the live checkout's exam path (~/src/jane-hegemon/pack/exams/lineage-N.json, real path), so a rehearsal's
        exam at another path ran its lanes unsandboxed (jh-l12-rehearse, Nov 29: gen 0's lanes had no bwrap). Mirrored
        read-only into OUT/cell-isolation.json with the live lineage-N entry under this exam's real path too
        (py_env sets JH_CELL_ISOLATION_FILE); no entry for lineage N: nothing written, the lanes as the file leaves them."""
        live = live or Path(os.environ.get("JH_CELL_ISOLATION_LIVE", str(JH / "fleet" / "cell-isolation.json")))
        if self.n is None or not live.is_file():
            return None
        doc = json.loads(live.read_text()) or {}
        ent = doc.get(os.path.realpath(Path.home() / "src/jane-hegemon/pack/exams" / f"lineage-{self.n}.json"))
        if not ent:
            return None
        doc = {**doc, os.path.realpath(self.exam_path): dict(ent)}
        (self.out / "cell-isolation.json").write_text(json.dumps(doc, indent=1) + "\n")
        return doc

    def required(self) -> None:
        """Generation 1's required candidates (the pack's requiredDrafts on the exam and the seed: D78/D104/D92)."""
        t0 = time.time()
        L = lineages_mod()
        farm = self.farm()
        champ = {str(p.relative_to(self.out / "seed-harness")): p.read_text()
                 for p in sorted((self.out / "seed-harness").rglob("*")) if p.is_file()}
        cf = self.out / "required-champion.json"
        cf.write_text(json.dumps(champ))
        r = self.sh(["node", "--preserve-symlinks", "--input-type=module", "-e", L.REQUIRED_JS], 240, cwd=farm / "jh",
                    env={**self.py_env(), "JH_REQ_PACK": str(farm / "jh/pack/pack.ts"), "JH_REQ_CHAMPION": str(cf),
                         "JH_REQ_RUN": str(self.run)})
        m = re.search(r"^JH-REQUIRED (.*)$", r.stdout or "", re.M)
        if r.returncode or not m:
            self.table.put("required", "the pack's requiredDrafts, gen 1, real", f"FAILED TO RUN: {(r.stderr or r.stdout)[-300:]}",
                           time.time() - t0, False)
            return
        req = json.loads(m.group(1))
        starts = [x for x in req if x.get("start")]
        res = "none" if not req else "; ".join(f"{x['label']} (start {x.get('start')}, changes {x['changed']})" for x in req)
        ok = not starts or self.a.allow_start_library
        self.table.put("required", "the pack's requiredDrafts for gen 1 on the exam and seed (D78/D104/D92 carries)",
                       ("FORCED START LIBRARY at gen 1 (D104: it resets the seed's learned library): " if starts else "")
                       + f"generation 1 required candidates: {res}", time.time() - t0, ok, {"required": req})

    def conformance(self, tag: str, boxes: bool | None = None) -> None:
        """stage/conformance.py check (host rows: readers + compile path; box probe of the booked boxes' campaigns),
        read-only (never gate/remediate: that re-stages boxes). Gen 0's box half runs once the core's first lane is up
        (the bundle the lanes run is synced to the box by then; before it, its readers cannot import)."""
        t0 = time.time()
        camps = sorted(self.campaigns) if boxes is not False else []
        boxes = bool(camps)
        rep = {"rows": [], "boxes": 0, "lanes_seen": 0}
        env = {**self.py_env(), **(self.lane_env() if self.boxes else {})}
        for i, camp in enumerate(camps or ["none-booked"]):   # campaign_boxes reads one campaign from capacity.json
            (self.run / "capacity.json").write_text(json.dumps({"campaign": camp}) + "\n")
            code = ("import json, sys\nfrom pathlib import Path\nfrom stage import conformance as C\n"
                    f"rep = C.check(Path({str(self.run)!r}), {('rehearse-' + tag + '-' + camp)!r}, boxes={boxes!r}, exam_path={str(self.exam_path)!r})\n"
                    "print('JH-CONF ' + json.dumps({k: rep[k] for k in ('ok', 'rows', 'boxes', 'lanes_seen')}, default=str))\n")
            r = self.sh(["python3", "-c", code], 900, env=env)
            m = re.search(r"^JH-CONF (.*)$", r.stdout or "", re.M)
            if r.returncode or not m:
                self.table.put(f"conformance-{tag}", "stage.conformance check (host + boxes), read-only",
                               f"FAILED TO RUN: {(r.stderr or r.stdout)[-300:]}", time.time() - t0, False)
                return
            one = json.loads(m.group(1))
            rep["rows"] += [x for x in one["rows"] if i == 0 or x["where"] != "host"]
            rep["boxes"] += one["boxes"]
            rep["lanes_seen"] += one["lanes_seen"]
        exp_sub, shared, bad, warn = [], [], [], []
        for row in rep["rows"]:
            if row["ok"] is True:
                continue
            if row["ok"] is None:
                warn.append(row)
            elif self.sub and row["key"] in LAB_KEYS:   # Hegemon (Nov 24): under a substitution every lab row is
                exp_sub.append(row)                       # an expected mismatch; every other row must pass
            elif row["where"] != "host" and row["key"] == "running episodes' lab":
                shared.append(row)   # another tenant's episodes on a shared box: not this run's
            else:
                bad.append(row)
        res = (f"{len(rep['rows'])} rows, {rep['boxes']} boxes, {rep['lanes_seen']} rehearsal lanes; "
               f"{len(bad)} mismatches" + (f": " + "; ".join(f"{b['where']}: {b['key']} want {json.dumps(b['want'], default=str)[:80]} have {json.dumps(b['have'], default=str)[:120]}" for b in bad[:6]) if bad else "")
               + (f"; {len(exp_sub)} expected mismatch (substitution)" if exp_sub else "")
               + (f"; {len(shared)} other tenants' episodes (shared box)" if shared else "")
               + (f"; {len(warn)} warnings" if warn else ""))
        how = "stage.conformance check, host rows + box probe" if boxes else "stage.conformance host rows (no box booked)"
        self.table.put(f"conformance-{tag}", how + ", read-only (the in-round gate's repair is not run)", res,
                       time.time() - t0, not bad, {"mismatches": bad, "substitution": exp_sub, "shared": shared,
                                                   "warnings": warn})

    def usetime(self) -> None:
        """D106: the night's use-time checks on the sets the exam names, as the night and the skills' readers call them."""
        t0 = time.time()
        L = lineages_mod()
        r = self.sh(["python3", "-c", L.USETIME_PY, self.exam_path], 900, env=self.py_env())
        m = re.search(r"^JH-USETIME (.*)$", r.stdout or "", re.M)
        if r.returncode or not m:
            self.table.put("usetime", "the night's use-time readers on the exam's real sets",
                           f"FAILED TO RUN: {(r.stderr or r.stdout)[-300:]}", time.time() - t0, False)
            return
        rows = json.loads(m.group(1))
        bad = [x for x in rows if x["ok"] is not True]
        self.table.put("usetime", "night.framesextra admission + pick, trainset per-cell rule, vlm multiscene, vla key "
                       "(real sets, real readers)", "; ".join(f"{x['key'].split(' (')[0]}: {'ok' if x['ok'] else 'STOP'} "
                                                               f"{str(x['have'])[:160]}" for x in rows) or "no use-time keys",
                       time.time() - t0, not bad and bool(rows), {"rows": rows})

    # ------------------------------------------------------------------------------------------------ lanes
    def book(self) -> None:
        """Lanes: --boxes id:n (already booked by the operator) or --book N (era2_box.py book on boxes whose READY.json
        lab is exactly the lab the lanes will run; never re-prepare a shared box)."""
        st = json.loads((JH / "fleet" / "status.json").read_text())
        by_id = {b["id"]: b for b in st.get("boxes") or []}
        if self.a.boxes:
            for x in self.a.boxes.split(","):
                k, v = x.split(":")
                self.boxes[k] = int(v)
        elif self.a.book:
            end = time.time() + 60 * self.a.wait_lanes
            while True:
                self._book_once(by_id)
                if sum(self.boxes.values()) >= min(self.a.book, self.a.min_lanes) or time.time() > end:
                    break
                say(f"lanes: {sum(self.boxes.values())} booked, want at least {min(self.a.book, self.a.min_lanes)}; "
                    "retrying in 2 min (bookings free up as authors' runs end)")
                time.sleep(120)
                st = json.loads((JH / "fleet" / "status.json").read_text())
                by_id = {b["id"]: b for b in st.get("boxes") or []}
        self._campaigns(by_id)

    def _book_once(self, by_id: dict) -> None:
        if True:
            want = self.sub or self.lab
            r = self.sh(["python3", HERE / "scripts/era2_box.py", "list"], 180)
            free = []
            for line in (r.stdout or "").splitlines():
                m = re.match(r"(i-[0-9a-f]+)\s+(\S+)\s+(\S+)\s+(\S+)\s+available\s+capacity (\d+)\s+booked (\d+)\s+free (\d+)", line)
                if m and "[final only]" not in line and "[iteration only" not in line and int(m.group(7)) > 0:
                    free.append((int(m.group(7)), m.group(1), m.group(3)))
            free.sort(key=lambda t: (not t[2].startswith("g7"), -t[0]))
            left = self.a.book - sum(self.boxes.values())
            for nfree, box, _typ in free:
                if left <= 0:
                    break
                if box in self.boxes:
                    continue
                lab = self.ready_lab(by_id.get(box) or {})
                if not lab or not lab.startswith(want[:7]):
                    say(f"{box}: READY.json lab {lab} is not {want}: not used (a shared box is never re-prepared)")
                    continue
                n = min(left, nfree, 4)
                hb = self.hold(box, n, want)
                if hb is None:
                    fr = re.search(r"(\d+) of \d+ slots free", self._last_hold_out)
                    if fr and 0 < int(fr.group(1)) < n:   # someone booked meanwhile: what is left
                        n = int(fr.group(1))
                        hb = self.hold(box, n, want)
                if hb is None:
                    say(f"{box}: booking refused: {self._last_hold_out.strip()[-200:]}")
                    continue
                m = re.match(r"(.*)", hb)
                self.bookings.append(m.group(1))
                self.boxes[box] = n
                left -= n
                with open(JH / "era2" / "box-share.txt", "a") as f:
                    f.write(f"{self.a.worker} ({now()[11:16]}Z): booked {n} lanes on {box} ({m.group(1)}) for the "
                            f"whole-generation rehearsal of {self.exam_path.name} (stage.lanes ports 8900+, lab {want}); "
                            "will give lanes back at once if a final run needs them (ask here).\n")

    def _campaigns(self, by_id: dict) -> None:
        for k in self.boxes:
            c = (by_id.get(k) or {}).get("campaign")
            if not c or not c.startswith("jh-era2-"):
                raise SystemExit(f"refused: {k} is not an era2 box (campaign {c})")
            self.campaigns.add(c)
        self.write_boxes()

    def write_boxes(self) -> None:
        """OUT/boxes.json (JH_REHEARSE_BOXES=@file: stage.lanes re-reads it, so a booking added mid-run is used at once,
        and one given back is dropped) + OUT/bookings.json."""
        tmp = self.out / "boxes.json.tmp"
        tmp.write_text(json.dumps(self.boxes) + "\n")
        tmp.replace(self.out / "boxes.json")
        (self.out / "bookings.json").write_text(json.dumps({"boxes": self.boxes, "bookings": self.bookings,
                                                           "holders": self.holders, "campaigns": sorted(self.campaigns)},
                                                          indent=1) + "\n")
        say(f"lanes: {self.boxes} (campaigns {sorted(self.campaigns)}, bookings {self.bookings})")

    def hold(self, box: str, n: int, want: str) -> str | None:
        """A booking held by this rehearsal's own process (`era2_box.py book --hold-pid <this pid> --hold-ledger <OUT>`,
        jh-booking-renew): renewed while this process lives (at most era2_box HARD_S, 12 h), ended 10 min after it is
        gone, kept as `overrun` while a lane tagged with this OUT still runs on the box; release() ends it at once. (Was
        a `run ... -- sleep 4h` holder: it let the lanes go after 4 h while the rehearsal ran on.) -> the booking id, or
        None (refused; the reason in _last_hold_out)."""
        r = self.sh(["python3", HERE / "scripts/era2_box.py", "book", "--worker", self.a.worker, "--box", box,
                     "--lanes", str(n), "--minutes", "120", "--lab-commit", want, "--hold-pid", str(os.getpid()),
                     "--hold-ledger", str(self.out), "--purpose",
                     f"jh-rehearse: whole-generation rehearsal of {self.exam_path.name} (D106; stage.lanes ports 8900+)"],
                    600, cwd=HERE)
        txt = (r.stdout or "") + (r.stderr or "")
        (self.out / f"hold-{box}.log").write_text(txt)
        m = re.search(r"\bbooked (b\d{4}-[0-9a-f]{4})\b", r.stdout or "")
        if r.returncode or not m:
            self._last_hold_out = txt
            return None
        return m.group(1)

    def ready_lab(self, b: dict) -> str | None:
        code = ("import json, sys\nfrom stage import box as B\nb = json.loads(sys.argv[1])\n"
                "bx = B.Box(id=b['id'], ip=b.get('ip') or b.get('public_ip') or '', name=b.get('name') or '', region=b.get('region') or '')\n"
                "print('READY ' + str((B.ready_info(bx) or {}).get('lab_commit')))\n")
        r = self.sh(["python3", "-c", code, json.dumps(b)], 90, env={"PYTHONPATH": str(HERE)})
        m = re.search(r"^READY (\S+)", r.stdout or "", re.M)
        return m.group(1) if m and m.group(1) != "None" else None

    def stop_lanes(self) -> None:
        """Every lane this rehearsal still holds in the fleet ledger (tagged with its OUT): stopped on its box
        (`fleet lanes-stop`: our lane processes only) and its reservation reaped. A stopped core leaves its lane jobs
        running on the boxes otherwise."""
        try:
            led = json.loads((JH / "fleet" / "stage-lanes.json").read_text())
        except (OSError, ValueError):
            return
        mine = [(k, v["box"]) for k, v in (led.get("lanes") or {}).items() if v.get("rehearsal") == str(self.out)]
        for lane, box in mine:
            self.sh(["python3", "-m", "fleet", "lanes-stop", "--box", box, "--lane", lane], 120,
                    env={"AWS_PROFILE": os.environ.get("AWS_PROFILE", "example-sso")})
        if mine:
            self.reap()
            say(f"stopped {len(mine)} lane(s) still running: {[m[0] for m in mine]}")

    def release(self) -> None:
        try:
            self.stop_lanes()
        except Exception as e:  # noqa: BLE001 - the bookings are released whatever happens here
            say(f"stopping lanes failed: {e!r}")
        for b in self.bookings:
            pid = self.holders.get(b)
            if pid:
                try:
                    os.killpg(pid, signal.SIGTERM)   # the holder's own session: its sleep ends, era2_box releases
                except ProcessLookupError:
                    pass
            time.sleep(2)
            self.sh(["python3", HERE / "scripts/era2_box.py", "release", "--id", b], 120)
        if self.bookings:
            with open(JH / "era2" / "box-share.txt", "a") as f:
                f.write(f"{self.a.worker} ({now()[11:16]}Z): released {', '.join(self.bookings)} ({self.boxes}).\n")
            say(f"released {self.bookings}")
        self.bookings = []

    # ------------------------------------------------------------------------------------------------ F_ref
    def refarm(self) -> subprocess.Popen | None:
        if not (self.exam.get("first_time") or {}).get("tasks"):
            self.table.put("refarm", "D83 F_ref arm", "the exam has no first-time block", 0, None, {"reason": "no first_time"})
            return None
        ref = os.environ.get("JH_REFERENCE_ARM") or str(JH / "reference/ref-r1rs-2c7c6cb5")
        log = open(self.out / "refarm.log", "a")
        env = {**os.environ, **self.py_env(), **self.lane_env(), "OMP_NUM_THREADS": "2",
               "JH_REHEARSE_CAP": str(self.a.refarm_cap)}
        p = subprocess.Popen(["timeout", "7200", sys.executable, "-m", "stage.refarm", "run", "--lineage", str(self.n),
                              "--exam", str(self.exam_path), "--max-lanes", str(self.a.refarm_lanes), "--ref", ref],
                             cwd=str(self.repo), env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                             start_new_session=True)
        (self.out / "refarm.pid").write_text(f"{p.pid}\n")
        self._refarm_t0 = time.time()
        return p

    def refarm_result(self, p: subprocess.Popen | None, wait_s: float) -> None:
        if p is None:
            return
        try:
            p.wait(timeout=max(1, wait_s))
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGTERM)   # its own session (exact pid group); nothing written
            self.table.put("refarm", f"D83 F_ref arm on the first-time dev cells, capped (≤{self.a.refarm_lanes} lanes)",
                           "not finished in the rehearsal's time; stopped", time.time() - self._refarm_t0, False)
            return
        rp = self.out / "refarm" / "results" / f"lineage-{self.n}.json"
        if not rp.exists():
            tail = (self.out / "refarm.log").read_text()[-300:]
            self.table.put("refarm", "D83 F_ref arm", f"no result (rc {p.returncode}): {tail}", time.time() - self._refarm_t0, False)
            return
        r = json.loads(rp.read_text())
        self.table.put("refarm", f"D83 F_ref arm on the first-time dev cells, capped (≤{self.a.refarm_cap} cells, "
                       f"{self.a.refarm_lanes} lanes)", f"F_ref {r.get('f_ref')} ({r.get('valid')}/{r.get('cells')} valid)",
                       time.time() - self._refarm_t0, bool(r.get("valid")), {"f_ref": r.get("f_ref")})

    # ------------------------------------------------------------------------------------------------ the core
    def core(self) -> None:
        unit = f"jh-rehearse-{self.out.name}"[:80]
        farm = self.farm()
        path = f"{Path.home()}/.pi/agent/bin:{Path.home()}/.local/bin:{Path.home()}/.cargo/bin:/usr/local/bin:{os.environ.get('PATH', '')}"
        env = {**self.py_env(), **self.lane_env(), "AWS_PROFILE": "example-sso", "AWS_REGION": "us-east-1", "AWS_PAGER": "",
               "GIT_TERMINAL_PROMPT": "0", "PATH": path, "HOME": str(Path.home()), "JH_PYTHON": "python3",
               "JH_NIGHT_SLICE": "jh-rehearse.slice", "JH_NIGHT_MEMORY_MAX": "3G", "JH_CONFORMANCE": "0",
               "JH_REFERENCE_ARM": "", "JH_TIMING_EVENTS": "1", "JH_DEV_PER_NIGHT": "1", "JH_GUARD_WITH_DEV": "1",
               "JH_NIGHT_SLOTS": "0", "JH_REHEARSAL_FIRST": "1", "JH_TAIL_PACK": "1", "JH_TAIL_DUP": "0",
               "JH_DEV_SPECULATE": "0", "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2", "MKL_NUM_THREADS": "2",
               "PYTHONPATH": str(farm / "jh")}
        if getattr(self.a, "stop_after_nights", False):   # R2-FA4-A2: stage.round stops gen 0 after its nights
            env["JH_REHEARSE_STOP_AFTER_NIGHTS"] = "1"
        if (self.out / "seed-library.json").exists():
            env["JH_SEED_LABEL"] = str(json.loads((self.out / "seed-library.json").read_text()).get("label") or "")
        sets = [f"--setenv={k}={v}" for k, v in env.items()]
        argv = ["systemd-run", "--user", f"--unit={unit}", "--collect", "--slice=jh-rehearse.slice",
                f"--working-directory={farm / 'jh'}", *sets, "-p", "CPUQuota=300%", "-p", "MemoryMax=8G",
                "-p", "OOMPolicy=continue", f"--property=StandardOutput=append:{self.run / 'core.log'}",
                f"--property=StandardError=append:{self.run / 'core.log'}",
                "node", "--preserve-symlinks", "--preserve-symlinks-main", str(farm / "hegemon/core/cli.ts"), "run",
                "--pack", str(farm / "jh/pack"), "--domain", "harness", "--out", str(self.run), "--generations", "1",
                "--candidates", str(self.a.candidates), "--drafter", "bedrock", "--effort", "high", "--bar", "0.95"]
        active = self.sh(["systemctl", "--user", "is-active", unit], 20).stdout.strip() == "active"
        if not active:
            self.sh(["systemctl", "--user", "set-property", "jh-rehearse.slice", "CPUQuota=300%", "MemoryMax=8G"], 30)
            r = self.sh(argv, 60)
            if r.returncode:
                raise RuntimeError(f"systemd-run: {r.stderr[-300:]}")
        (self.out / "core.unit").write_text(unit + "\n")
        say(f"core started as {unit} (log {self.run / 'core.log'})")
        t0 = time.time()
        deadline = t0 + 60 * self.a.max_min
        seen_day, stop_at, why = None, None, ""
        marker_at = None   # --stop-after-nights: when the round's stop marker was first seen (bounded exit wait)
        last_book = time.time()
        while True:
            time.sleep(30)
            if self.a.book and sum(self.boxes.values()) < self.a.book and time.time() - last_book > 180:
                last_book = time.time()
                try:   # bookings free up as authors' runs end: top up to --book (never more)
                    st0 = json.loads((JH / "fleet" / "status.json").read_text())
                    self._book_once({b["id"]: b for b in st0.get("boxes") or []})
                    self._campaigns({b["id"]: b for b in st0.get("boxes") or []})
                except Exception as e:  # noqa: BLE001 - a failed top-up leaves the lanes as they are
                    say(f"booking top-up failed: {e!r}")
            ev = self.events()
            ev1 = self.events_since(ev)
            st = self.sh(["systemctl", "--user", "is-active", unit], 20).stdout.strip()
            g1day = next((e for e in ev1 if e.get("event") == "arm-started" and str(e.get("candidate", "")).startswith("g1-")
                          and e.get("phase") == "day"), None)
            if g1day and seen_day is None:
                seen_day = time.time()
                say(f"gen 1 day shift started ({g1day.get('candidate')}, {g1day.get('n')} cells)")
            if self.campaigns and not self.table.get("conformance-g0-boxes") and any(
                    e.get("event") == "shift-started" for e in ev):
                try:   # the box half of gen 0's check, on the lanes the rehearsal's own runner just set up
                    self.conformance("g0-boxes")
                except Exception as e:  # noqa: BLE001
                    self.table.put("conformance-g0-boxes", "raised", f"{type(e).__name__}: {e}"[:300], 0, False)
            if getattr(self.a, "stop_after_nights", False):
                bad = self.forbidden_arms(ev)
                if bad:   # never expected (stage.round exits first): stop at once, the stop-after-nights row FAILS
                    stop_at, why = time.time(), f"FAULT: {bad[0]} under --stop-after-nights"
                elif (self.run / "rounds" / "g0-jane-harness-seed" / STOP_MARKER).exists():
                    # v2 (Astra HOLD): the marker alone is not the stop. Wait, bounded, for the core to exit on its own
                    # (stage.round exits 86 -> the core's g0-dev evaluate fails -> the node process ends); stop_rows
                    # then needs the core.log exit-86 line as well. A core still running at the bound is a FAULT.
                    if marker_at is None:
                        marker_at = time.time()
                        say(f"stop marker seen; waiting up to {STOP_EXIT_WAIT_S} s for the core to exit")
                    if st in ("inactive", "failed"):
                        why = "stopped after the nights (--stop-after-nights)"
                    elif time.time() - marker_at > STOP_EXIT_WAIT_S:
                        stop_at, why = time.time(), (f"FAULT: the core was still {st} {STOP_EXIT_WAIT_S} s after the "
                                                     "stop marker (--stop-after-nights)")
            elif seen_day is not None and getattr(self.a, "gen1_night", False):
                nd = tested_g1_night(self.run)
                if nd is not None and (nd / "night.json").exists():
                    stop_at, why = time.time(), f"gen 1's tested candidate's night ended ({nd.parent.name})"
            elif seen_day is not None:
                ran = [e for e in ev1 if e.get("event") in ("shift-started", "shift-scored", "lane-launched")
                       and str(e.get("candidate", "")).startswith("g1-")]
                if ran or time.time() - seen_day > 600:
                    stop_at, why = time.time(), ("its first shift ran" if ran else "10 min after the day arm started")
            if stop_at or st != "active" or time.time() > deadline:
                break
        if getattr(self.a, "stop_after_nights", False):   # what stop_rows reads: did the core exit by itself?
            self.stop_wait = {"marker_seen": marker_at is not None, "exited_by_itself": st in ("inactive", "failed"),
                              "unit_state": st, "waited_s": round(time.time() - marker_at, 1) if marker_at else None,
                              "bound_s": STOP_EXIT_WAIT_S}
        if st == "active":
            self.sh(["systemctl", "--user", "stop", unit], 120)
            say(f"core stopped ({why or 'the rehearsal time cap'})")
        self.reap()
        self.core_rows(time.time() - t0, why, st)

    def events(self) -> list[dict]:
        p = self.run / "events.jsonl"
        out = []
        if p.exists():
            for line in p.read_text(errors="replace").splitlines():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
        return out

    def events_since(self, ev: list[dict]) -> list[dict]:
        """--redo-gen1: only the events from the redo on (ISO 'ts' strings compare in time order)."""
        return [e for e in ev if not self.since or str(e.get("ts", "")) >= self.since]

    def exam_digest(self) -> str:
        """The exam digest the core pins in state.json: the pack's `domains` line under the rehearsal's capped counts."""
        farm = self.farm()
        r = self.sh(["node", "--preserve-symlinks", "--preserve-symlinks-main", farm / "hegemon/core/cli.ts",
                     "domains", "--pack", farm / "jh/pack"], 180, cwd=farm / "jh",
                    env={**self.py_env(), **self.cap_env()})
        m = re.search(r"\bexam ([0-9a-f]{16})\b", r.stdout or "")
        if not m:
            raise RuntimeError(f"no exam digest from the pack (rc {r.returncode}): {(r.stderr or r.stdout)[-300:]}")
        return m.group(1)

    def redo_gen1(self, digest: str | None = None) -> dict:
        """--redo-gen1 (see the module doc): set generation 1 aside and re-pin state.json, so the core drafts gen 1
        again with this exam and checkout from the finished gen 0. -> the record written to OUT/redo-gen1.json."""
        sp = self.run / "state.json"
        if not sp.exists():
            raise SystemExit(f"refused: --redo-gen1 needs a finished generation 0 ({sp} is missing)")
        st = json.loads(sp.read_text())
        if int(st.get("gen") or 0) != 0:
            raise SystemExit(f"refused: --redo-gen1: state.json is at gen {st.get('gen')} (gen 1 has a verdict)")
        unit = (self.out / "core.unit").read_text().strip() if (self.out / "core.unit").exists() else ""
        if unit and self.sh(["systemctl", "--user", "is-active", unit], 20).stdout.strip() == "active":
            raise SystemExit(f"refused: --redo-gen1: the core unit {unit} is still running")
        g0 = self.out / "exam-gen0.json"
        diff = exam_diff(json.loads(g0.read_text()), self.exam) if g0.exists() else ["(no OUT/exam-gen0.json: unknown)"]
        diff = list(dict.fromkeys(ft_mask(p) for p in diff))
        why = {}
        for x in list(getattr(self.a, "redo_allow", None) or []):
            k, _, w = x.partition("=")
            why[k.strip()] = w.strip()
        allow = list(why)
        allowed = [p for p in diff if p.split(" ")[0].split(".")[0] not in REDO_GEN1_ONLY
                   and any(p.split(" ")[0] == x or p.split(" ")[0].startswith(x + ".") for x in allow)]
        gen0_read = [p for p in diff if p.split(" ")[0].split(".")[0] not in REDO_GEN1_ONLY and p not in allowed]
        digest = digest or self.exam_digest()
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        aside = self.run / f"_redo-{stamp}"
        aside.mkdir(parents=True)
        moved = []
        for p in [self.run / "gens" / "gen-1", *sorted((self.run / "rounds").glob("g1-*")),
                  *sorted((self.run / "evals").glob("g1-*"))]:
            if p.exists() or p.is_symlink():
                dst = aside / p.parent.name / p.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                p.rename(dst)
                moved.append(str(p.relative_to(self.run)))
        cq = self.run / "candidate-queue.json"
        try:
            cq_gen = int((json.loads(cq.read_text()) or {}).get("gen") or 0) if cq.exists() else 0
        except (ValueError, OSError):
            cq_gen = 0
        if cq_gen >= 1:      # an earlier gen 1's queue (its deferred drafts were set aside above)
            cq.rename(aside / cq.name)
            moved.append(cq.name)
        shutil.copy2(sp, aside / "state.json")
        old = st.get("examDigest")
        if old != digest:
            st["examDigest"] = digest
            tmp = sp.with_name("state.json.tmp")
            tmp.write_text(json.dumps(st, indent=2) + "\n")
            tmp.replace(sp)
        self.since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        rec = {"at": now(), "since": self.since, "exam": str(self.exam_path), "repo": str(self.repo),
               "digest_gen0": old, "digest_gen1": digest, "exam_diff": diff, "gen0_may_read": gen0_read,
               "allowed_by_instruction": allowed,
               "limits": {x: why[x] for x in allow if why.get(x)},
               "moved_to": str(aside), "moved": moved}
        (self.out / "redo-gen1.json").write_text(json.dumps(rec, indent=1) + "\n")
        self.table.rows = [r for r in self.table.rows if r["stage"] not in REDO_GEN1_ROWS]
        self.table.path.write_text(json.dumps(self.table.rows, indent=1, default=str) + "\n")
        self.table.put("redo-gen1", "gen 1 again on the finished gen 0 (gens/gen-1, rounds/g1-*, evals/g1-* set aside; "
                       "state.json re-pinned to this exam's digest; gen 0 not re-run)",
                       f"gen 0 digest {old} -> gen 1 digest {digest}; exam paths changed vs OUT/exam-gen0.json: "
                       f"{diff or 'none'}" + (f"; GEN 0 MAY READ: {gen0_read} (re-run gen 0 or rule it)" if gen0_read else "")
                       + (f"; allowed by instruction (--redo-allow): {allowed}: gen 0 ran without it"
                          if allowed and not any(why.values()) else "")
                       + ("; LIMITS by instruction (--redo-allow; gen 0 was not measured on this exam here): "
                          + " | ".join(f"{x}: {why[x] or 'gen 0 ran without it'}" for x in allow) + f" (diff paths: {allowed})"
                          if allowed and any(why.values()) else "")
                       + f"; moved {len(moved)} to {aside.name}", 0, not gen0_read, rec)
        return rec

    def reap(self) -> None:
        """The stopped runners' lanes on the booked boxes (stage status --reap: dead runners' reservations)."""
        r = self.sh(["python3", "-m", "stage", "status", "--reap"], 600, env={**self.py_env(), **self.lane_env(),
                                                                          "AWS_PROFILE": "example-sso"})
        say(f"lanes reaped (rc {r.returncode})")

    def core_rows(self, wall: float, why: str, unit_state: str) -> None:
        ev = self.events()
        ev1 = self.events_since(ev)
        seed = "g0-jane-harness-seed"
        rd = self.run / "rounds" / seed
        log_txt = (self.run / "core.log").read_text(errors="replace") if (self.run / "core.log").exists() else ""
        err = re.findall(r"^hegemon: .*$|Error: .*$", log_txt, re.M)

        def ts_of(kind, **kw):
            xs = [e for e in ev if e.get("event") == kind and all(e.get(k) == v for k, v in kw.items())]
            return xs

        def span(phase, cand=seed):
            a = [e for e in ev if e.get("candidate") == cand and e.get("phase") == phase and e.get("event") in ("arm-started", "arm-complete")]
            if len(a) < 2:
                return 0.0
            t = [time.mktime(time.strptime(e["ts"][:19], "%Y-%m-%dT%H:%M:%S")) for e in a if e.get("ts")]
            return max(t) - min(t) if t else 0.0

        def arm_row(stage, name, how):
            p = rd / "arms" / f"{name}.json"
            if not p.exists():
                self.table.put(stage, how, f"no arm ({'; '.join(err[-2:]) or 'not reached'})", span(name.split('.')[0]), False)
                return []
            rows = json.loads(p.read_text())
            v = sum(1 for r in rows if r.get("valid"))
            s = sum(1 for r in rows if r.get("valid") and r.get("success"))
            tasks = sorted({str(r.get("scenario", "")).split("/")[0] for r in rows})
            prof = sorted({str(r.get("scenario", "")).split("/")[-1] for r in rows})
            self.table.put(stage, how, f"{len(rows)} cells, {v} valid, {s} success; {len(tasks)} tasks; profiles {prof}",
                           span(rows[0].get("phase", name) if rows else name), v > 0, {"tasks": tasks})
            return rows

        cap = f"capped: coverage subset ≤{self.a.cap} cells (stage/rehearsecap.py)"
        arm_row("gen0-day", "day", f"day shift, real lanes, L2 on, {cap}")
        nj = rd / "night" / "night.json"
        if nj.exists():
            n = json.loads(nj.read_text())
            lib = Path(n.get("library_out") or "")
            ok = lib.exists() and any(lib.rglob("*"))
            ts = rd / "night" / "train" / "trainset.json"
            snap = json.loads(ts.read_text()) if ts.exists() else {}
            g = n.get("gpu_train") or {}
            ran = {"workspace": f"{n.get('orders')} orders, {n.get('shift_rows')} rows",
                   "trainset snapshot": f"{len(snap.get('files') or [])} files" if snap else "MISSING",
                   "frames_extra stations": "populated" if snap.get("stations") else
                   ("MISSING" if (self.exam.get("night") or {}).get("frames_extra") else "no key"),
                   "rehearsals": len(n.get("rehearsals") or []), "gpu jobs": g.get("jobs_run", 0),
                   "code gate runs": (n.get("code") or {}).get("n", 0), "ship": f"{n.get('shipped')} ({n.get('ship_reason')})"}
            nev = "; ".join(f"{k} {v}" for k, v in ran.items())
            if not snap or ran["frames_extra stations"] == "MISSING":
                ok = False
            nx = int(self.exam.get("nights") or 1)
            self.table.put("gen0-night", f"Jane's real night (devbox sandbox, slice 8G), {min(nx, self.a.nights)} of the exam's {nx} "
                           f"nights, wall cap ≤{self.a.night_min} min; "
                           f"rehearsal arms {cap}", f"library_out {lib.name} ({'present' if lib.exists() else 'MISSING'}), "
                           f"wall {n.get('wall_s')} s; {nev}" + ("; NOT exercised by Jane tonight: " + ", ".join(
                               k for k in ("rehearsals", "gpu jobs", "code gate runs") if not ran[k]) if not all(
                               ran[k] for k in ("rehearsals", "gpu jobs", "code gate runs")) else ""),
                           float(n.get("wall_s") or 0), ok, {"night": {k: n.get(k) for k in ('shipped', 'rehearsal', 'usage')}})
        else:
            self.table.put("gen0-night", "Jane's real night", f"no night.json ({'; '.join(err[-2:]) or 'not reached'})", 0, False)
        if getattr(self.a, "stop_after_nights", False):
            self.stop_rows(rd, ev, err, why, unit_state, wall)
            return
        arm_row("gen0-dev-off", "dev-off", f"dev L2 off on the night's library, {cap}")
        arm_row("gen0-dev-on", "dev-on", f"dev L2 on on the night's library, {cap}")
        arm_row("gen0-guard", "g0-guard", f"guard (D63 guard-with-dev), {cap}")
        sp = self.run / "state.json"
        if sp.exists():
            s = json.loads(sp.read_text())
            line = next((x for x in log_txt.splitlines() if "gen 0 seed:" in x), "")
            self.table.put("gen0-state", "the core's gen-0 record (state.json: dev + guard complete under the capped counts)",
                           line.split("gen 0 seed:")[-1].strip() or f"champion {s.get('champion', {}).get('id')}", 0, True)
        else:
            self.table.put("gen0-state", "the core's gen-0 record", f"no state.json ({'; '.join(err[-2:]) or 'not reached'})", 0, False)
        g1 = self.run / "gens" / "gen-1"
        req = g1 / "required.json"
        rq = json.loads(req.read_text()) if req.exists() else None
        req_lines = re.findall(r"^.*(?:D78|D92|D104):.*$", log_txt, re.M)
        self.table.put("gen1-required", "the core's requiredCandidates (pack.requiredDrafts: start library, D92/D104 carries)",
                       (f"{len(rq['candidates'])} required: " + "; ".join(f"{c['label']} kept={c['kept']} {c['problems'][:1]}" for c in rq["candidates"])
                        if rq else "none required") + (f" | {req_lines[-1][:160]}" if req_lines else ""), 0,
                       None if not (g1 / "dossier.md").exists() else not (rq and any(json.dumps(c).count("start-library") for c in rq["candidates"])),
                       {"reason": "gen 1 not reached"} if not (g1 / "dossier.md").exists() else None)
        dr = g1 / "drafted.json"
        att = g1 / "draft-attempts.jsonl"
        attempts = [json.loads(x) for x in att.read_text().splitlines() if x.strip()] if att.exists() else []
        probs = [f"{a.get('kind')}: {p}" for a in attempts for ps in (a.get("errors") or {}).values() for p in ps]
        if dr.exists():
            ids = json.loads(dr.read_text())["ids"]
            self.table.put("gen1-draft", "the real drafter (Bedrock) for 1 slot, through the pack's lint (allowlist, Veil, "
                           "exam leaks, novelty)", f"drafted {ids}; {len(attempts)} attempt(s), lint problems seen: "
                           f"{[str(p)[:100] for p in probs[:4]]}", 0, bool(ids))
        else:
            self.table.put("gen1-draft", "the real drafter through the lint", f"no drafted.json ({len(attempts)} attempts; "
                           f"{[str(p)[:100] for p in probs[:3]]}; {'; '.join(err[-2:])})", 0, False if (g1 / "dossier.md").exists() else None,
                           None if (g1 / "dossier.md").exists() else {"reason": "gen 1 not reached"})
        g1day = [e for e in ev1 if e.get("event") == "arm-started" and str(e.get("candidate", "")).startswith("g1-") and e.get("phase") == "day"]
        self.table.put("gen1-day-start", "the drafted candidate's round: day shift started, then the rehearsal stops it",
                       (f"{g1day[0].get('candidate')}: day arm of {g1day[0].get('n')} cells started; stopped ({why})"
                        if g1day else f"not reached (core unit {unit_state}; {'; '.join(err[-2:])})"), 0, bool(g1day))
        if getattr(self.a, "gen1_night", False):
            nd = tested_g1_night(self.run)
            nds = [nd] if nd is not None else []
            nj1 = nds[0] / "night.json" if nds else None
            if nj1 is not None and nj1.exists():
                n = json.loads(nj1.read_text())
                reh = n.get("rehearsals") or []
                ce = clock_evidence(nds[0])
                self.table.put("gen1-night", "the drafted candidate's night (capped like gen 0's), real Jane, with the exam's "
                               "night keys (night.clock_lines)", f"{nds[0].parent.name}: shipped {n.get('shipped')} "
                               f"({n.get('ship_reason')}); {len(reh)} rehearsal(s) {[r.get('status') for r in reh]}; "
                               f"clock lines seen {ce['clock_lines_seen']}; README end block "
                               f"{'present' if ce['readme_end'] else 'MISSING'}; wall {n.get('wall_s')} s; ${n.get('usd')}",
                               n.get("wall_s") or 0, bool(ce["readme_end"]), {"clock": ce})
            else:
                self.table.put("gen1-night", "the drafted candidate's night", f"no night.json ({why or unit_state})", 0,
                               False if g1day else None, None if g1day else {"reason": "gen 1's day not reached"})
        self.table.put("core", "hegemon core run (gen 0 + gen 1 start), real; the lineage's speed levers except "
                       "JH_TAIL_DUP=0 and JH_DEV_SPECULATE=0 (no duplicate or speculative lanes on shared boxes); the "
                       "in-round conformance gate off (JH_CONFORMANCE=0: its repair re-stages boxes; the read-only check "
                       "runs as conformance-*); F_ref as its own stage", f"unit ended {unit_state}; {why or 'cap'}",
                       wall, not err or bool(g1day), {"errors": err[-5:]})

    # ------------------------------------------------------------------------------------------------ --stop-after-nights
    STOP_REASON = "not run by design: --stop-after-nights (R2-FA4-A2: day + nights only, no gen-0 dev / guard, no gen 1)"

    def forbidden_arms(self, ev: list[dict]) -> list[str]:
        """--stop-after-nights: everything that must NOT exist: an arm event on a dev / guard / held-out split or of a
        gen-1 candidate, a dev / guard / speculative arm file of gen 0, the core's g0-dev / g0-guard evals, state.json,
        gens/gen-1. [] when the stop held."""
        out = [f"arm-started {e.get('candidate')} {e.get('split')}/{e.get('phase')}" for e in ev
               if e.get("event") == "arm-started" and (e.get("split") in ("dev", "guard", "heldout")
                                                     or str(e.get("candidate", "")).startswith("g1-"))]
        for rd in sorted(self.run.glob("rounds/g0-*")):
            out += [f"arm file {p.relative_to(self.run)}" for p in sorted((rd / "arms").glob("*.json"))
                    if p.name.startswith(("dev-", "g0-guard", "spec-"))]
            if (rd / "spec").exists():
                out.append(f"speculative pair dir {(rd / 'spec').relative_to(self.run)}")
        out += [f"{p.relative_to(self.run)}" for p in (self.run / "evals" / "g0-dev.json", self.run / "evals" / "g0-guard.json",
                                                       self.run / "state.json", self.run / "gens" / "gen-1") if p.exists()]
        out += [f"{p.relative_to(self.run)}" for p in sorted(self.run.glob("rounds/g1-*"))]
        return out

    def expected_nights(self) -> int:
        """--stop-after-nights: the night count gen 0's round MUST run, from the settings alone (never from the round's
        marker): the exam's count for the seed round (night_counts.champion_g0 when the exam has night_counts, else
        `nights`, as stage/round.py arm_nights) capped by --nights (= JH_REHEARSE_NIGHTS, stage/rehearsecap.py nights)."""
        nc = self.exam.get("night_counts")
        base = int(nc["champion_g0"]) if isinstance(nc, dict) and "champion_g0" in nc else int(self.exam.get("nights") or 1)
        return max(1, min(max(1, base), int(self.a.nights)))

    def stop_rows(self, rd: Path, ev: list[dict], err: list[str], why: str, unit_state: str, wall: float) -> None:
        """--stop-after-nights rows (see the module doc). v2 (Astra HOLD on d4a380a5): each row is computed from the
        settings and the files, never from what the marker claims:
          gen0-nights          the expected count (expected_nights()) of DISTINCT run paths rounds/<seed>, <seed>.n1, ...
                               each has a valid night.json (an object whose library_out exists and is not empty, the
                               library_outs pairwise distinct), and no night.json exists beyond them;
          stop-forbidden-arms  zero dev / guard / held-out / gen-1 / state artefacts or arm events (forbidden_arms),
                               on its own: no other check enters it;
          stop-after-nights    the marker is the expected one (candidate, exit 86, nights == expected, night_dirs and
                               library_outs == the paths above), the core exited by itself within the bounded wait,
                               core.log holds `stage.round round exited 86 (log <this round's round.log>)`, and the
                               forbidden list is empty;
          core                 all of the above and no other core error line."""
        seed = rd.name
        exp = self.expected_nights()
        nx = int(self.exam.get("nights") or 1)
        paths = [(rd if k == 0 else rd.parent / f"{seed}.n{k}") / "night" / "night.json" for k in range(exp)]
        extra = sorted(str(p.relative_to(self.run)) for p in rd.parent.glob(f"{seed}.n*/night/night.json")
                       if p not in paths)
        lines, ok, libs = [], len(set(paths)) == exp, []
        for k, nj in enumerate(paths):
            try:
                n = json.loads(nj.read_text()) if nj.exists() else None
            except (ValueError, OSError) as e:
                lines.append(f"night {k}: unreadable night.json ({type(e).__name__})")
                ok = False
                continue
            if not isinstance(n, dict):
                lines.append(f"night {k}: no night.json at {nj.relative_to(self.run)}")
                ok = False
                continue
            lib = Path(str(n.get("library_out") or ""))
            if not n.get("library_out") or not lib.exists() or not any(lib.rglob("*")):
                lines.append(f"night {k}: night.json has no library_out on disk ({n.get('library_out')!r})")
                ok = False
                continue
            libs.append(lib.resolve())
            t, hc = n.get("timing") or {}, n.get("hard_cap") or {}
            lines.append(f"night {k}: wall {n.get('wall_s')} s, finish {t.get('finish_min')} of {t.get('cap_min')} min, "
                         f"{len(n.get('rehearsals') or [])} rehearsal(s), {(n.get('code') or {}).get('n', 0)} code gate "
                         f"run(s), threads_alive {hc.get('threads_alive')}, shipped {n.get('shipped')}")
        if len(set(libs)) != len(libs):
            lines.append("the nights' library_outs are not distinct")
            ok = False
        if extra:
            lines.append(f"night records beyond the expected {exp}: {extra}")
            ok = False
        nights_ok = ok and len(libs) == exp
        self.table.put("gen0-nights", f"every night of gen 0's round: {exp} expected from the settings (--nights "
                       f"{self.a.nights}, the exam's {nx}), each a distinct run path with a valid night.json and its own "
                       "in-night rehearsals", "; ".join(lines) or "no night", 0, nights_ok,
                       {"expected": exp, "found": len(libs), "paths": [str(p.relative_to(self.run)) for p in paths]})
        bad = self.forbidden_arms(ev)
        self.table.put("stop-forbidden-arms", "no gen-0 dev / guard / held-out arm, no speculative pair, no gen-0 record, "
                       "no gen-1 candidate, draft or arm event (checked on its own)",
                       "none exists" if not bad else f"MUST NOT EXIST: {bad[:6]}", 0, not bad, {"forbidden": bad[:20]})
        mk_p = rd / STOP_MARKER
        try:
            mk = json.loads(mk_p.read_text()) if mk_p.exists() else None
        except (ValueError, OSError):
            mk = None
        mk = mk if isinstance(mk, dict) else None

        def same(xs, ys) -> bool:
            try:
                return isinstance(xs, list) and len(xs) == len(ys) and all(
                    Path(str(x)).resolve() == Path(str(y)).resolve() for x, y in zip(xs, ys))
            except (OSError, RuntimeError):
                return False
        want_dirs = [p.parent for p in paths]
        rlog = (rd / "round.log").resolve()
        exit86 = [x for x in err if (m := re.match(rf"^hegemon: stage\.round round exited {STOP_AFTER_NIGHTS_RC} "
                                                   r"\(log (.+)\)$", x)) and Path(m.group(1)).resolve() == rlog]
        sw = getattr(self, "stop_wait", None) or {}
        checks = {
            "marker present": mk is not None,
            f"marker candidate == {seed}": bool(mk) and mk.get("candidate") == seed,
            f"marker exit == {STOP_AFTER_NIGHTS_RC}": bool(mk) and mk.get("exit") == STOP_AFTER_NIGHTS_RC,
            f"marker nights == {exp} (settings)": bool(mk) and mk.get("nights") == exp,
            "marker night_dirs == the expected run paths": bool(mk) and same(mk.get("night_dirs"), want_dirs),
            "marker library_outs == the night records'": bool(mk) and nights_ok and same(mk.get("library_outs"), libs),
            f"core exited by itself within {STOP_EXIT_WAIT_S} s of the marker": bool(sw.get("marker_seen"))
            and bool(sw.get("exited_by_itself")) and unit_state in ("inactive", "failed"),
            f"core.log: stage.round round exited {STOP_AFTER_NIGHTS_RC} for {seed}": bool(exit86),
            "no forbidden artefact": not bad,
        }
        failed = [k for k, v in checks.items() if not v]
        held = not failed
        self.table.put("stop-after-nights", "stage.round stopped gen 0 after its nights (JH_REHEARSE_STOP_AFTER_NIGHTS): "
                       f"marker as expected, a real exit {STOP_AFTER_NIGHTS_RC}, no dev / guard arm, no gen-0 record, "
                       "no gen-1 draft",
                       (f"stopped at {mk.get('ts')} after {exp} night(s), exit {STOP_AFTER_NIGHTS_RC} seen in core.log, core "
                        f"exited ({unit_state}) {sw.get('waited_s')} s after the marker; none of dev / guard / gen 1 exists"
                        if held else f"NOT HELD: {failed}" + (f"; MUST NOT EXIST: {bad[:6]}" if bad else "")),
                       0, held, {"checks": checks, "forbidden": bad[:20], "wait": sw, "expected_nights": exp})
        for stage in ("gen0-dev-off", "gen0-dev-on", "gen0-guard", "gen0-state", "gen1-required", "gen1-draft",
                      "gen1-day-start"):
            self.table.put(stage, "not run", self.STOP_REASON, 0, None, {"reason": "--stop-after-nights"})
        stop_err = [x for x in err if x not in exit86]
        self.table.put("core", "hegemon core run, gen 0 day + nights only (--stop-after-nights: stage.round exits with "
                       f"{STOP_AFTER_NIGHTS_RC} after the nights; the core's g0-dev evaluate fails on it, so no gen-0 "
                       "record and no gen-1 draft); the lineage's speed levers except JH_TAIL_DUP=0 and "
                       "JH_DEV_SPECULATE=0; the in-round conformance gate off (JH_CONFORMANCE=0)",
                       f"unit ended {unit_state}; {why or 'cap'}" + (f"; other errors: {stop_err[-2:]}" if stop_err else "")
                       + ("" if held and nights_ok else "; the stop did NOT hold (gen0-nights / stop-after-nights)"),
                       wall, held and nights_ok and not stop_err, {"errors": err[-5:]})

    def night_gate(self) -> None:
        """The night's code gate (night.jlbuild gate: Rust build, clippy, tests, replay on the day's shift logs) on the
        night's library_out, run directly when Jane's night ran none (a night that rehearses nothing never gates; under a
        short cap Jane declines to rehearse). Its sandbox work dir is under /data/floor (night.sandbox refuses
        /data/jane-hegemon binds), removed afterwards."""
        t0 = time.time()
        rd = self.run / "rounds" / "g0-jane-harness-seed"
        nj = rd / "night" / "night.json"
        if not nj.exists():
            self.table.put("night-gate", "night.jlbuild gate on the night's library", "no night.json", 0, False)
            return
        n = json.loads(nj.read_text())
        if not (self.exam.get("night") or {}).get("library"):
            self.table.put("night-gate", "night.jlbuild gate", "the exam has no Rust library key", 0, None,
                           {"reason": "no night.library"})
            return
        runs = int((n.get("code") or {}).get("n") or 0)
        if runs:
            self.table.put("night-gate", "the night's own code gate (in Jane's night)", f"{runs} gate run(s), "
                           f"{(n.get('code') or {}).get('passed')} passed", 0, bool((n.get("code") or {}).get("passed")))
            return
        g = Path("/data/floor") / f"jh-{self.out.name}-gate"
        shutil.rmtree(g, ignore_errors=True)
        g.mkdir(parents=True)
        shutil.copytree(n["library_out"], g / "lib", symlinks=True)
        shutil.copytree(self.out / "seed-library", g / "base", symlinks=True)
        logs = rd / "night" / "workspace" / "shiftlogs"
        shutil.copytree(logs, g / "shiftlogs", symlinks=True) if logs.is_dir() else (g / "shiftlogs").mkdir()
        r = self.sh(["systemd-run", "--user", "--scope", "-q", "--slice=jh-rehearse.slice", "-p", "CPUQuota=300%",
                     "-p", "MemoryMax=4G", "python3", "-m", "night.jlbuild", "gate", "--lib", g / "lib", "--logs",
                     g / "shiftlogs", "--out", g / "out", "--exam", self.exam_path, "--base", g / "base"], 1500,
                    env={**self.py_env(), "PATH": f"{Path.home()}/.cargo/bin:/usr/local/bin:/usr/bin:/bin"})
        gj = g / "out" / "gate.json"
        res = json.loads(gj.read_text()) if gj.exists() else {}
        shutil.copy2(gj, self.out / "night-gate.json") if gj.exists() else None
        steps = ", ".join(f"{s.get('step')} {'ok' if s.get('ok') else 'FAIL'}" for s in res.get("steps") or [])
        try:   # the gate's cache belongs to the build user: removed as the nights remove theirs (sudo, floor only)
            from night import sandbox as SB  # noqa: PLC0415
            SB.sudo_rm(g, timeout=600)
        except Exception as e:  # noqa: BLE001 - a leftover scratch dir under /data/floor is not a failed stage
            say(f"night-gate: {g} not removed: {e!r}")
        self.table.put("night-gate", "night.jlbuild gate run directly on the night's library_out (Jane's night ran no "
                       "gate: she did not rehearse)", (f"gate {'ok' if res.get('ok') else 'FAILED'}: {steps}" if res else
                                                     f"no gate.json (rc {r.returncode}: {(r.stderr or r.stdout)[-240:]})"),
                       time.time() - t0, bool(res.get("ok")))

    # ------------------------------------------------------------------------------------------------ the pack side
    PACK_JS = r"""
import { readFileSync, existsSync } from "node:fs";
const pack = (await import(process.env.JH_RH_PACK)).default();
const { compare, selectionGate, DEFAULT_PROMOTION } = await import(process.env.JH_RH_STATS);
const runs = JSON.parse(readFileSync(process.env.JH_RH_DEV, "utf8")).filter((r) => r.valid);
const rule = { ...DEFAULT_PROMOTION, ...(pack.promotion ?? {}) };
const cmp = compare(runs, runs, rule);
const gate = selectionGate(cmp, rule);
const extra = pack.gate ? pack.gate(runs, runs, { phase: "selection", split: "dev", rule }) : [];
const { era2Dossier } = await import(process.env.JH_RH_FAMILIES);
const { championRepeatSwitch } = await import(process.env.JH_RH_PAIRING);
const rep = championRepeatSwitch(process.env.JH_RH_RUN);
const exam = JSON.parse(readFileSync(process.env.JH_EXAM, "utf8"));
const fam = era2Dossier(runs, exam);
console.log("JH-PACK " + JSON.stringify({ n: runs.length, objective: cmp.objective, parts: cmp.parts ?? null,
  passed: gate.passed && extra.length === 0, reasons: [...gate.reasons, ...extra],
  families: fam.filter((l) => l.startsWith("| ") && !l.startsWith("| family") ), era2: fam.length > 0,
  repeat: rep ? { fromGen: rep.fromGen, path: rep.path } : null }));
"""

    def pack_side(self) -> None:
        """The pack and the core on the gen-0 results: compare + selectionGate + the pack's gate (families, regression,
        first-time L2-on) on a self-pairing of the seed's dev arm (delta 0 by construction: the code path, not a number),
        the per-family lines, the gen-1 dossier's blocks, D83 F_ref next to F."""
        t0 = time.time()
        dev = self.run / "evals" / "g0-dev.json"
        if not dev.exists():
            self.table.put("pack-side", "compare/gates/families/dossier on gen 0", "no evals/g0-dev.json (gen 0 not complete)",
                           0, False)
            return
        farm = self.farm()
        r = self.sh(["node", "--preserve-symlinks", "--input-type=module", "-e", self.PACK_JS], 240, cwd=farm / "jh",
                    env={**self.py_env(), "JH_RH_PACK": str(farm / "jh/pack/pack.ts"),
                         "JH_RH_STATS": str(farm / "hegemon/core/stats.ts"), "JH_RH_DEV": str(dev),
                         "JH_RH_FAMILIES": str(farm / "jh/pack/families.ts"),
                         "JH_RH_PAIRING": str(farm / "jh/pack/pairing.ts"), "JH_RH_RUN": str(self.run),
                         **self.cap_env()})
        m = re.search(r"^JH-PACK (.*)$", r.stdout or "", re.M)
        parts = []
        ok = True
        if r.returncode or not m:
            parts.append(f"compare/gates FAILED TO RUN: {(r.stderr or r.stdout)[-240:]}")
            ok = False
        else:
            p = json.loads(m.group(1))
            parts.append(f"self-paired compare on {p['n']} runs: objective {p['objective'].get('cand')} (delta "
                         f"{p['objective'].get('delta')}); gate ran: {'pass' if p['passed'] else 'fail (a self-pair has delta 0: expected): ' + '; '.join(map(str, p['reasons']))[:160]}")
            parts.append(f"per-family rows (families.ts era2Dossier): {len(p['families'])}" +
                         (f" ({' / '.join(x.strip('| ').split(' | ')[0] + ' O ' + x.strip('| ').split(' | ')[3] for x in p['families'])})"[:400] if p["families"] else ""))
            if self.exam.get("era") and not p["families"]:
                ok = False
        dz = self.run / "gens" / "gen-1" / "dossier.md"
        if dz.exists():
            t = dz.read_text(errors="replace")
            heads = [h for h in re.findall(r"^## (.+)$", t, re.M)]
            parts.append(f"gen-1 dossier: {len(t)} chars, {len(heads)} sections" + (
                f", family block {'yes' if any('famil' in h.lower() for h in heads) else 'NO'}" if self.exam.get("era") else ""))
            if self.exam.get("era") and not any("famil" in h.lower() for h in heads):
                ok = False
        else:
            parts.append("gen-1 dossier: not written (gen 1 not reached)")
            ok = False
        rp = self.out / "refarm" / "results" / f"lineage-{self.n}.json"
        if rp.exists():
            L = lineages_mod()
            f = L.ft_f(json.loads(dev.read_text()))
            fr = json.loads(rp.read_text()).get("f_ref")
            parts.append(f"D83: F {f if f is None else round(f, 3)} vs F_ref {fr} (F - F_ref "
                         f"{None if f is None or fr is None else round(f - fr, 3)})")
        else:
            parts.append("D83: no F_ref result (see refarm)")
        if m and not r.returncode:
            rp_ = json.loads(m.group(1)).get("repeat")
            parts.append(f"D105 champion repeat: switch {'ON from gen ' + str(rp_['fromGen']) if rp_ else 'off'} (its arm "
                         "starts with gen 1's first dev arm and its pairing report at gen 1's verdict: not reached, the "
                         "rehearsal stops gen 1 at its day shift)")
        self.table.put("pack-side", "core compare + selectionGate + pack gate on gen 0's dev arm (self-paired: the code "
                       "path, not a verdict), families, dossier, D83", " | ".join(parts), time.time() - t0, ok)

    # ------------------------------------------------------------------------------------------------ the table
    def report(self) -> int:
        rows = self.table.rows if self.table else []
        order = {s: i for i, s in enumerate(["preflight", "required", "conformance-g0", "usetime", "conformance-g0-boxes",
                                             "refarm", "gen0-day",
                                             "gen0-night", "gen0-nights", "stop-forbidden-arms", "stop-after-nights", "night-gate", "gen0-dev-off", "gen0-dev-on", "gen0-guard", "gen0-state",
                                             "pack-side", "redo-gen1", "gen1-required", "gen1-draft", "gen1-day-start",
                                             "gen1-night", "conformance-g1", "core"])}
        rows = sorted(rows, key=lambda r: order.get(r["stage"], 99))
        have = {r["stage"] for r in rows}
        for s in getattr(self, "requested", []):   # a requested stage with no row did not run (interrupted, raised early)
            if s not in have:
                rows.append({"stage": s, "how": "requested", "result": "DID NOT RUN (interrupted before its row)",
                             "seconds": 0, "ok": False})
        lines = []
        if self.sub:
            lines.append(f"lab substituted {self.sub} for {self.lab}: pipeline faults caught, physics and scores not "
                         f"lineage {self.n}'s")
        for k, s in sorted(self.kind_subs().items()):
            lines.append(f"kind routing NOT exercised for kind {k}: its cells ran on kind {s} boxes (no box of kind {k} "
                         "could be started)")
        lines += ["| stage | ran real / shrunk how / skipped why | result | seconds |", "|---|---|---|---|"]
        bad = []
        for r in rows:
            mark = {True: "", False: "FAIL: ", None: "SKIPPED: "}[r["ok"]]
            why = (r.get("detail") or {}).get("reason") if r["ok"] is None else None
            if r["ok"] is False or (r["ok"] is None and not why):
                bad.append(r["stage"])
            lines.append(f"| {r['stage']} | {r['how']}{f' (skipped: {why})' if why else ''} | {mark}{r['result']} | {r['seconds']} |")
        lines += self.box_lines()
        lines += self.coverage_lines()
        lines.append("")
        lines.append(("REHEARSAL FAILED: " + ", ".join(bad)) if bad else "REHEARSAL PASSED: every stage ran")
        if self.sub:
            lines.append(f"(lab substituted {self.sub} for {self.lab}: no score above is a lineage-{self.n} number)")
        txt = "\n".join(lines) + "\n"
        (self.out / "TABLE.md").write_text(txt)
        print(txt)
        return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exam", required=True)
    ap.add_argument("--seed-harness", required=True)
    ap.add_argument("--seed-library", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--repo", default=str(HERE), help="the checkout whose code is rehearsed (default: this one)")
    ap.add_argument("--lanes-campaign", default=None, help="an own campaign's boxes (all lanes); else --boxes / --book")
    ap.add_argument("--boxes", default=None, help="i-a:4,i-b:2: lanes already booked through era2_box.py")
    ap.add_argument("--book", type=int, default=0, help="book this many lanes through era2_box.py (at most 4 per box)")
    ap.add_argument("--worker", default="jh-rehearse")
    ap.add_argument("--min-lanes", type=int, default=3, help="with --book: wait until at least this many are booked")
    ap.add_argument("--wait-lanes", type=int, default=45, help="with --book: minutes to wait for --min-lanes")
    ap.add_argument("--lab-commit", default=None, help="run the lanes on this lab tree instead of the exam's (printed)")
    ap.add_argument("--cap", type=int, default=24)
    ap.add_argument("--cover", choices=["condition"], default=None,
                    help="the scored dev arms also keep one cell per (task, condition) (D111 rule 4 arms; JH_REHEARSE_COVER)")
    ap.add_argument("--kind-sub", default=None, help="K:S: gpu kind K's cells run on kind S boxes (no box of K could be "
                    "started; the table's first lines say 'kind routing NOT exercised for kind K')")
    ap.add_argument("--night-min", type=int, default=60,
                    help="the night's wall cap (min); at 25 Jane declined to rehearse (lineage 9 rehearsal, Nov 24)")
    ap.add_argument("--nights", type=int, default=1, help="the round's nights, at most the exam's (D106: one night)")
    ap.add_argument("--candidates", type=int, default=3, help="gen 1's slots, as the lineage (carries take slots)")
    ap.add_argument("--refarm-lanes", type=int, default=1)
    ap.add_argument("--refarm-cap", type=int, default=8, help="F_ref's cell cap (one per first-time task first)")
    ap.add_argument("--max-min", type=int, default=150, help="the core's wall cap (min)")
    ap.add_argument("--carry", default=None, help="an operator carry file (driver/carry-candidates-lineage-N.json form)")
    ap.add_argument("--champion-repeat", action="store_true")
    ap.add_argument("--no-live-operator-files", action="store_true",
                    help="do not mirror driver/{carry-candidates,champion-repeat}-lineage-N.json (default: mirrored)")
    ap.add_argument("--allow-start-library", action="store_true")
    ap.add_argument("--stage", nargs="*", default=None, choices=ALL)
    ap.add_argument("--resume", action="store_true", help="skip stages already in OUT/stages.json with ok")
    ap.add_argument("--redo-allow", action="append", default=[], metavar="PATH[=WHY]",
                    help="with --redo-gen1: an exam path gen 0 may read that may still differ (an operator's instruction; "
                         "the row names it; =WHY names the limit in the row)")
    ap.add_argument("--gen1-night", action="store_true",
                    help="the core runs on through gen 1's candidate day and night; stops when that night's night.json is "
                         "written (the gen1-night row: result + night.clock_lines evidence)")
    ap.add_argument("--redo-gen1", action="store_true",
                    help="with --resume: generation 1 again (required, draft, day start, pack side, conformance-g1) on the "
                         "finished gen 0, with this --exam and --repo (gen 1's dirs set aside, state.json re-pinned)")
    ap.add_argument("--stop-after-nights", action="store_true",
                    help="R2-FA4-A2: gen 0's day shift and nights only (with their in-night rehearsals); stop before the "
                         "gen-0 dev / guard arms and the gen-1 draft (JH_REHEARSE_STOP_AFTER_NIGHTS)")
    a = ap.parse_args(argv)
    if a.stop_after_nights and (a.gen1_night or a.redo_gen1):
        raise SystemExit("refused: --stop-after-nights stops before gen 1: not with --gen1-night / --redo-gen1")

    def _term(signum, _frame):   # systemctl stop / timeout: release the bookings and write the table (finally below)
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, _term)
    signal.signal(signal.SIGHUP, _term)
    R = Rehearsal(a)
    stages = a.stage or ALL
    R.requested = [s for s in stages if s not in ("preflight",)]
    R.preflight() if "preflight" in stages or not R.table else None
    if a.lanes_campaign:
        if not a.lanes_campaign.startswith("jh-era2-rehearse"):
            raise SystemExit(f"refused: --lanes-campaign {a.lanes_campaign}: only the rehearsal's own jh-era2-rehearse* "
                             "campaign (stage.lanes prepares its boxes to the exam's lab); never jh-l1 / jh-night / "
                             "jh-mj / jh-parity, and a shared author's box only through --book / --boxes")
        R.campaigns.add(a.lanes_campaign)
    lanes_needed = any(s in stages for s in ("refarm", "core", "conformance-g0", "conformance-g1"))
    if lanes_needed and (a.boxes or a.book):
        R.book()
    if a.redo_gen1:
        if not a.resume:
            raise SystemExit("refused: --redo-gen1 needs --resume (gen 0's rows and run dir are kept)")
        R.redo_gen1()
        R.requested = [*R.requested, "redo-gen1"]
    done = lambda s: a.resume and (r := R.table.get(s)) is not None and r["ok"]  # noqa: E731
    rc = 1
    ref = None
    try:
        for s in ("required", "conformance-g0", "usetime"):
            if s in stages and not done(s):
                try:
                    R.required() if s == "required" else R.conformance("g0", boxes=False) if s == "conformance-g0" else R.usetime()
                except Exception as e:  # noqa: BLE001 - a stage that raises is a FAIL row, never a silent pass
                    R.table.put(s, "raised", f"{type(e).__name__}: {e}"[:300], 0, False)
        if "refarm" in stages and not done("refarm"):
            if R.boxes or a.lanes_campaign:
                ref = R.refarm()
            else:
                R.table.put("refarm", "D83 F_ref arm", "no lanes booked", 0, None, {"reason": "no lanes (--book/--boxes)"})
        if "core" in stages and not done("core"):
            if R.boxes or a.lanes_campaign:
                try:
                    R.core()
                except Exception as e:  # noqa: BLE001
                    R.table.put("core", "hegemon core run", f"raised {type(e).__name__}: {e}"[:300], 0, False)
            else:
                R.table.put("core", "hegemon core run", "no lanes booked", 0, None, {"reason": "no lanes (--book/--boxes)"})
        if "night-gate" in stages and not done("night-gate"):
            try:
                R.night_gate()
            except Exception as e:  # noqa: BLE001
                R.table.put("night-gate", "raised", f"{type(e).__name__}: {e}"[:300], 0, False)
        if ref is not None:
            R.refarm_result(ref, 1800 if "core" not in stages else 900)
        if a.stop_after_nights:
            for s in ("pack-side", "conformance-g1"):
                if s in stages and not done(s):
                    R.table.put(s, "not run", R.STOP_REASON, 0, None, {"reason": "--stop-after-nights"})
        if "pack-side" in stages and not done("pack-side") and not a.stop_after_nights:
            try:
                R.pack_side()
            except Exception as e:  # noqa: BLE001
                R.table.put("pack-side", "raised", f"{type(e).__name__}: {e}"[:300], 0, False)
        if "conformance-g1" in stages and not done("conformance-g1") and not a.stop_after_nights:
            try:
                R.conformance("g1")
            except Exception as e:  # noqa: BLE001
                R.table.put("conformance-g1", "raised", f"{type(e).__name__}: {e}"[:300], 0, False)
    finally:
        R.release()
        rc = R.report()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
