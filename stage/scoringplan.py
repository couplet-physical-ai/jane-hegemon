"""The scoring plan (SPEED ORDER, l12-world/exam.md, Dec 1 05:29Z; rules R1-R4): RUN/scoring-plan.json.

    {"schema": 1, "rules": ["R1"] | ["R1", "R2", "R3"(, "R4")], "kept_file": "<path, relative to RUN>",
     "kept_sha256": "<hex>", "list_kind": "result-selected" | "uniform", "defining_arms": ["<cand>/<arm>", ...],
     "set_by": "...", "ts": "...", "why": "..."}

A result-selected list names the arms whose results defined it (`defining_arms`): never a score, never an R1 donor,
re-run as a fresh pass when scored. A uniform list (lowest seeds, no results used) has none; then, as with R1 alone, a
D95-voided night's arms may donate rows already finished for the input library.

Absent file: every function here answers "no plan" and stage/round.py runs byte for byte as before.

- R1 (one scoring per distinct library per generation): every scoring arm (dev L2 off, dev L2 on, guard) has a key =
  sha256 of everything that can change what its cells compute (`r1_key`): the library package's bytes (every file,
  models included), every harness file a dev/guard shift reads (round.scored_files), the learned skills' checkpoints,
  the exam file's bytes, the lab commit and the box bundle ref (world + apparatus), the arm kind (dev-off / dev-on /
  guard) and the kept list. Within one generation the first arm to claim a key (claims are taken in night order by the
  round's main thread) scores it; every other arm with that key takes its rows (`cached_from`). Rules ["R1"] alone
  change no cell list and no count (every cell still gets its row): outside the exam digest.
- R2/R3 (kept cells): only kept dev/guard cells are scheduled (lane-job key `exclude`, job id unchanged so a restarted
  round re-adopts its running lanes); a row of a non-kept cell is dropped before any score (uniform exclusion). The
  core's expected counts become the kept counts (`expected`), so this is an exam amendment (new digest).
- R4 is not implemented by this module (see research/L12-speed/prune-apply.md).

Refused (SystemExit, fail closed): a kept cell that is not a dev/guard scoring cell of this exam (day, train,
rehearsal, basefill, held-out and sealed cells can never be named), a scenario left with no seed, a dropped
first-time-dev cell, a dropped regression-scenario cell (its gate's planned count is the exam's), a sha mismatch, an
unknown rule, R2/R3 without a kept file.

CLI: python -m stage.scoringplan expected --run RUN | --exam EXAM   ({"plan": null} or {"dev", "guard", "rules", ...})
     python -m stage.scoringplan check --run RUN                      (exit 2 on a problem)
     python -m stage.scoringplan normalize --run RUN [--apply] [--backup DIR]   (plan caches from before plan_kept_only)
     python -m stage.scoringplan sha FILE
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import socket
import sys
import time
from pathlib import Path

PLAN = "scoring-plan.json"
RULES = ("R1", "R2", "R3", "R4")
CUT_RULES = ("R2", "R3", "R4")
SCORING_SPLITS = ("dev", "guard")


class PlanError(SystemExit):
    pass


def sha256_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _norm_cells(raw, exam: dict) -> set[tuple[str, str, int]]:
    """Kept-file contents -> {(split, scenario, seed)}. Accepted: {"dev": [...], "guard": [...]} (also under "cells"),
    a list of {split, scenario, rep?, seed} or "split:scenario#rep#seed" strings; a key without its seed
    ("scenario#rep") takes the exam's seed of that cell."""
    out: set[tuple[str, str, int]] = set()
    seeds = None

    def seed_of(split: str, scen: str, rep: int) -> int:
        nonlocal seeds
        if seeds is None:
            seeds = {(sp, c["scenario"], int(c["rep"])): int(c["seed"]) for sp, cs in full_cells(exam).items() for c in cs}
        k = (split if split != "dev-on" else "dev", scen, rep)
        if k not in seeds:
            raise PlanError(f"scoring plan: kept cell {split}:{scen}#{rep} is not a scoring cell of this exam")
        return seeds[k]

    def one(split: str, x) -> None:
        if isinstance(x, dict):
            split = str(x.get("split") or split)
            scen, seed, rep = str(x["scenario"]), x.get("seed"), x.get("rep")
            if seed is None:
                seed = seed_of(split, scen, int(rep))
        else:
            s = str(x)
            if "|" in s:   # "<arm>|scenario#rep#seed" (jh-l12-prune-backtest's kept-*.json): dev-off/dev-on -> dev
                a, s = s.split("|", 1)
                split = {"dev-off": "dev", "dev-on": "dev", "dev": "dev", "g0-guard": "guard", "guard": "guard"}.get(a, a)
            elif ":" in s.split("#")[0] and s.split(":", 1)[0] in SCORING_SPLITS + ("train", "heldout", "day"):
                split, s = s.split(":", 1)
            parts = s.split("#")
            if len(parts) == 3:
                scen, rep, seed = parts[0], int(parts[1]), int(parts[2])
            elif len(parts) == 2:
                scen, rep = parts[0], int(parts[1])
                seed = seed_of(split, scen, rep)
            else:
                raise PlanError(f"scoring plan: unreadable kept cell {x!r}")
        if split not in SCORING_SPLITS:
            raise PlanError(f"scoring plan: kept cell {x!r} is a {split} cell: only dev and guard scoring cells may be "
                            "named (training, day, basefill, rehearsal and held-out cells are never touched)")
        out.add((split, scen, int(seed)))

    if isinstance(raw, dict) and "cells" in raw and not ({"dev", "guard"} & set(raw)):
        raw = raw["cells"]
    if isinstance(raw, dict):
        for split, xs in raw.items():
            if split in ("_doc", "sha256", "rung", "meta", "counts", "s_keep", "g_keep"):
                continue
            if split not in SCORING_SPLITS:
                raise PlanError(f"scoring plan: kept file section {split!r}: only dev and guard may be named")
            for x in xs:
                one(split, x)
    elif isinstance(raw, list):
        for x in raw:
            one("dev", x)
    else:
        raise PlanError("scoring plan: kept file must be a dict {dev, guard} or a list of cells")
    return out


def full_cells(exam: dict) -> dict[str, list[dict]]:
    """Every scoring cell of the exam: dev L2 off (known + graduated + first-time dev), dev L2 on, guard."""
    from stage import firsttime as FT  # noqa: PLC0415
    from stage import round as R  # noqa: PLC0415
    ft = FT.frozen(exam)
    known = R.known_scenarios("dev", exam)
    dev = R.dev_off_cells(known, exam["reps"], exam) + (FT.dev_off_cells(exam) if ft else [])
    on = R.cells_for("dev", known, exam.get("dev_on_reps", [0]), exam) + (FT.dev_on_cells(exam) if ft else [])
    gs = R.known_scenarios("guard", exam)
    guard = R.cells_for("guard", gs, list(range(exam["reps"])), exam)
    if any(FT.tid_of(s) for s in gs):
        guard = [c for s in gs for c in (FT.graduated_cells(exam, "guard", [s], lambda _s: exam["reps"]) if FT.tid_of(s)
                                         else R.cells_for("guard", [s], list(range(exam["reps"])), exam))]
    from stage import toplines as TL  # noqa: PLC0415
    if TL.on(exam):   # L13 (exam `dynamics`): the dynamics dev and guard cells (L2 off only); absent: as before
        from stage import dyncells as DC  # noqa: PLC0415
        dev = dev + R.dyn_dev_cells(exam)
        guard = guard + R.dyn_cells("guard", DC.guard_scenarios(exam), exam, list(range(exam["reps"])))
    return {"dev": dev, "dev-on": on, "guard": guard}


class Plan:
    def __init__(self, run: Path, spec: dict, exam: dict, path: Path):
        self.run, self.spec, self.exam, self.path = Path(run), spec, exam, Path(path)
        self.sha = sha256_file(path)
        rules = spec.get("rules")
        if not isinstance(rules, list) or not rules or any(r not in RULES for r in rules) or "R1" not in rules:
            raise PlanError(f"scoring plan {path}: rules {rules!r} must be ['R1'] or ['R1', 'R2', 'R3'(, 'R4')] "
                            "(R5 is not applied by the SPEED ORDER entry)")
        self.rules = list(rules)
        for k in ("set_by", "ts"):
            if not spec.get(k):
                raise PlanError(f"scoring plan {path}: `{k}` is required (who set it and when)")
        self.defining = {str(x) for x in spec.get("defining_arms") or []}
        self.list_kind = spec.get("list_kind")
        self.kept: dict[str, set[tuple[str, int]]] | None = None
        self.kept_sha = None
        if self.cuts:
            if self.list_kind not in ("result-selected", "uniform"):
                raise PlanError(f"scoring plan {path}: list_kind {self.list_kind!r} must be 'result-selected' or 'uniform'")
            if self.list_kind == "uniform" and self.defining:
                raise PlanError(f"scoring plan {path}: a uniform list uses no results: defining_arms must be empty")
            if self.list_kind == "result-selected" and not self.defining:
                raise PlanError(f"scoring plan {path}: a result-selected list must name the arms whose results defined it "
                                "(defining_arms): they are never a score")
            kf = spec.get("kept_file")
            if not kf:
                raise PlanError(f"scoring plan {path}: rules {self.rules} need `kept_file` and `kept_sha256`")
            kp = Path(kf) if Path(kf).is_absolute() else self.run / kf
            got = sha256_file(kp)
            if got != str(spec.get("kept_sha256") or ""):
                raise PlanError(f"scoring plan {path}: kept file {kp} sha256 {got} != kept_sha256 {spec.get('kept_sha256')}")
            self.kept_path, self.kept_sha = kp, got
            cells = _norm_cells(json.loads(kp.read_text()), exam)
            self.kept = {s: {(sc, sd) for sp, sc, sd in cells if sp == s} for s in SCORING_SPLITS}
            self._validate()

    @property
    def voided_donors(self) -> bool:
        """R1 donors may include a D95-voided night's arms (their library is the input's, byte-identical) unless the list
        was selected on results (then those arms are the evidence and never a score)."""
        return self.list_kind != "result-selected"

    @property
    def cuts(self) -> bool:
        return any(r in CUT_RULES for r in self.rules)

    def _validate(self) -> None:
        from stage import firsttime as FT  # noqa: PLC0415
        full = full_cells(self.exam)
        allk = {"dev": {(c["scenario"], int(c["seed"])) for c in full["dev"]},
                "guard": {(c["scenario"], int(c["seed"])) for c in full["guard"]}}
        for s in SCORING_SPLITS:
            bad = sorted(self.kept[s] - allk[s])
            if bad:
                raise PlanError(f"scoring plan: {len(bad)} kept {s} cells are not {s} scoring cells of this exam "
                                f"(e.g. {bad[0][0].split('/')[0][:1]}...#{bad[0][1]})")
            scen = {sc for sc, _ in allk[s]}
            empty = sorted(scen - {sc for sc, _ in self.kept[s]})
            if empty:
                raise PlanError(f"scoring plan: {len(empty)} {s} scenarios keep no seed (every scenario stays in the "
                                "objective with at least one seed)")
        ft_drop = [c for c in full["dev"] if FT.tid_of(c["scenario"]) and FT.tid_of(c["scenario"]) not in
                   set(FT.graduated_tids(self.exam)) and (c["scenario"], int(c["seed"])) not in self.kept["dev"]]
        if ft_drop:
            raise PlanError(f"scoring plan: {len(ft_drop)} first-time-dev cells dropped (R2 never cuts them)")
        reg = set((((self.exam.get("dev_reps") or {}).get("regression") or {}).get("scenarios") or ()))
        reg_drop = [c for c in full["dev"] if c["scenario"] in reg and (c["scenario"], int(c["seed"])) not in self.kept["dev"]]
        if reg_drop:
            raise PlanError(f"scoring plan: {len(reg_drop)} regression-scenario dev cells dropped (the regression gate "
                            "counts the exam's planned cells)")

    # ------------------------------------------------------------------------------------------- R2/R3: kept cells
    def is_kept(self, split: str, scenario: str, seed) -> bool:
        if self.kept is None or split not in SCORING_SPLITS:
            return True
        return (str(scenario), int(seed)) in self.kept[split]

    def split_kept(self, cells: list[dict], split: str) -> tuple[list[dict], list[dict]]:
        k = [c for c in cells if self.is_kept(split, c["scenario"], c["seed"])]
        x = [c for c in cells if not self.is_kept(split, c["scenario"], c["seed"])]
        return k, x

    def filter_rows(self, rows: list[dict], split: str) -> list[dict]:
        if self.kept is None:
            return rows
        return [r for r in rows if self.is_kept(split, r["scenario"], r["seed"])]

    def expected(self) -> dict:
        full = full_cells(self.exam)
        if self.kept is None:
            return {"dev": len(full["dev"]), "guard": len(full["guard"])}
        return {"dev": sum(1 for c in full["dev"] if self.is_kept("dev", c["scenario"], c["seed"])),
                "guard": sum(1 for c in full["guard"] if self.is_kept("guard", c["scenario"], c["seed"])),
                "dev_on": sum(1 for c in full["dev-on"] if self.is_kept("dev", c["scenario"], c["seed"]))}

    def full_counts(self) -> dict:
        full = full_cells(self.exam)
        return {"dev": len(full["dev"]), "guard": len(full["guard"]), "dev_on": len(full["dev-on"])}

    # ------------------------------------------------------------------------------------------------ R1: the cache
    def r1_key(self, lib_pkg: Path, cand_dir: Path | None, kind: str, skills: dict | None, salt: str | None = None) -> str:
        from stage import round as R  # noqa: PLC0415
        h = hashlib.sha256(b"jh-scoring-plan R1 v1\0")
        lib = Path(lib_pkg)
        if lib.exists():
            for p in sorted(x for x in lib.rglob("*") if x.is_file() and "__pycache__" not in x.parts):
                h.update(str(p.relative_to(lib)).encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
        else:
            h.update(f"(no package) {lib.name}".encode())
        h.update(b"\0harness\0" + json.dumps(R.scored_files(Path(cand_dir)) if cand_dir else {}, sort_keys=True).encode())
        h.update(b"\0skills\0" + json.dumps(skills or {}, sort_keys=True).encode())
        ex = os.environ.get("JH_EXAM")
        h.update(b"\0exam\0" + (hashlib.sha256(Path(ex).read_bytes()).digest() if ex and Path(ex).is_file()
                                else json.dumps(self.exam, sort_keys=True, default=str).encode()))
        h.update(f"\0lab {self.exam.get('lab_commit')} src {os.environ.get('JH_SRC_REF', '')} "
                 f"labenv {os.environ.get('JH_LAB_COMMIT', '')}\0kind {kind}\0kept {self.kept_sha}\0".encode())
        if salt:
            h.update(f"\0salt {salt}".encode())
        return h.hexdigest()

    def _cdir(self, gen) -> Path:
        d = self.run / "scoring-plan" / "r1" / f"g{gen}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @contextlib.contextmanager
    def _locked(self, gen):
        with open(self._cdir(gen) / ".lock", "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)

    @staticmethod
    def _alive(c: dict) -> bool:
        """The claim's owner process still runs: same host, its pid exists AND (when recorded) has the same start time
        (a reused pid, also another user's, is not the owner: review m5)."""
        if c.get("host") != socket.gethostname():
            return True
        try:
            pid = int(c["pid"])
        except (KeyError, TypeError, ValueError):
            return True
        st = _pid_start(pid)
        if st is None:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return False
            except PermissionError:
                return False   # another user's process: never our claimant
            return True
        return c.get("pid_start") in (None, st)

    def claim(self, gen, key: str, me: str) -> dict:
        """-> the key's claim {owner, ...}: mine if nobody live holds it (or holds it with a failed arm)."""
        p = self._cdir(gen) / f"{key[:32]}.json"
        with self._locked(gen):
            try:
                c = json.loads(p.read_text())
            except (OSError, ValueError):
                c = None
            if c and c.get("owner") != me and c.get("state") != "failed" and (c.get("state") == "done" or self._alive(c)):
                return c
            c = {"key": key, "owner": me, "pid": os.getpid(), "pid_start": _pid_start(os.getpid()),
                 "host": socket.gethostname(), "state": "claimed",
                 "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "plan_sha": self.sha}
            tmp = p.with_suffix(f".tmp.{os.getpid()}")
            tmp.write_text(json.dumps(c, indent=1))
            tmp.replace(p)
            return c

    def settle(self, gen, key: str, me: str, state: str, rows_path: Path | None = None) -> None:
        p = self._cdir(gen) / f"{key[:32]}.json"
        with self._locked(gen):
            try:
                c = json.loads(p.read_text())
            except (OSError, ValueError):
                return
            if c.get("owner") != me:
                return
            c.update(state=state, rows=str(rows_path) if rows_path else None,
                     settled=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            tmp = p.with_suffix(f".tmp.{os.getpid()}")
            tmp.write_text(json.dumps(c, indent=1))
            tmp.replace(p)

    def wait_rows(self, gen, key: str, me: str, poll: float = 10.0, max_wait_s: float | None = None
                  ) -> tuple[list[dict] | None, str]:
        """Wait for the key's owner to settle. -> (rows, owner) when it is done; (None, me) when the claim passed to me
        (owner failed, or died / a reused pid before settling: this arm scores the key itself). Bounded (review M3):
        after max_wait_s (default JH_SCORING_PLAN_WAIT_S, 8 h) it raises, so a hung wait becomes a round failure the
        driver sees (crash restart), never a silent hang. A done claim whose rows file is gone is taken over."""
        bound = float(max_wait_s if max_wait_s is not None else os.environ.get("JH_SCORING_PLAN_WAIT_S", 8 * 3600))
        t0 = time.time()
        while True:
            c = self.claim(gen, key, me)
            if c.get("owner") == me:
                return None, me
            if c.get("state") == "done":
                if c.get("rows") and Path(c["rows"]).exists():
                    return json.loads(Path(c["rows"]).read_text()), c["owner"]
                self.settle(gen, key, c["owner"], "failed")   # rows gone: the next claim() hands the key over
                continue
            if time.time() - t0 > bound:
                raise RuntimeError(f"scoring plan R1: {me} waited {bound:.0f} s for {c.get('owner')} (key {key[:16]}) "
                                   "without rows: failing the arm (the driver restarts the round)")
            time.sleep(poll)

    # -------------------------------------------------------------------------------------------------- records
    def record(self, rd: Path, name: str, rec: dict) -> None:
        d = Path(rd) / "scoring-plan"
        d.mkdir(parents=True, exist_ok=True)
        rec = {"plan_sha256": self.sha, "rules": self.rules, "kept_sha256": self.kept_sha,
               "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **rec}
        tmp = d / f"{name}.json.tmp.{os.getpid()}"
        tmp.write_text(json.dumps(rec, indent=1, default=str))
        tmp.replace(d / f"{name}.json")


def _pid_start(pid: int) -> str | None:
    """/proc/<pid>/stat start time (field 22), or None (no /proc, or no such process)."""
    try:
        raw = Path(f"/proc/{int(pid)}/stat").read_text()
        return raw.rsplit(")", 1)[1].split()[19]
    except (OSError, ValueError, IndexError):
        return None


_CACHE: dict = {}


def plan_path(run: Path) -> Path:
    return Path(run) / PLAN


def load(run: Path, exam: dict | None = None) -> Plan | None:
    """The run's plan (validated once per process), or None without RUN/scoring-plan.json. JH_SCORING_PLAN (set by the
    pack to the plan sha256 it loaded, or "none"): a plan on disk that differs from what the lineage process loaded is
    refused (the core's expected counts were fixed at its start: restart the unit)."""
    p = plan_path(run)
    want = os.environ.get("JH_SCORING_PLAN")
    if not p.exists():
        if want and want != "none":
            raise PlanError(f"scoring plan: the lineage process loaded plan {want[:12]} but {p} is gone: restart the unit")
        return None
    st = p.stat()
    ck = (str(p), st.st_mtime_ns, st.st_size)
    if ck not in _CACHE:
        if exam is None:
            from stage import round as R  # noqa: PLC0415
            exam = R.EXAM
        _CACHE.clear()
        _CACHE[ck] = Plan(run, json.loads(p.read_text()), exam, p)
    plan = _CACHE[ck]
    if want is not None and want != plan.sha:
        raise PlanError(f"scoring plan: {p} (sha {plan.sha[:12]}) is not the plan the lineage process loaded "
                        f"({want[:12]}): restart the unit")
    return plan


def run_of_exam(exam_path: str) -> Path | None:
    m = re.search(r"lineage-(\d+)\.json$", str(exam_path))
    if not m:
        return None
    return Path(os.environ.get("JH_RUNS", "/data/jane-hegemon/runs")) / f"lineage-{m.group(1)}"


def check(run: Path) -> list[str]:
    """Plan problems: the plan itself (refusals), records and every plan-era arm cache holding a non-kept cell."""
    probs: list[str] = []
    try:
        plan = load(run)
    except SystemExit as e:
        return [str(e)]
    if plan is None:
        return []
    for rd in sorted((Path(run) / "rounds").glob("*")):
        for p in sorted((rd / "arms").glob("*.plan.json")):
            try:
                rows = json.loads(p.read_text())
            except (OSError, ValueError):
                probs.append(f"{p}: unreadable")
                continue
            split = "guard" if "guard" in p.name else "dev"
            bad = [r for r in rows if not plan.is_kept(split, r["scenario"], r["seed"]) and not r.get("excluded")
                   and not r.get("cutoff")]
            if bad and plan.cuts:
                probs.append(f"{p}: {len(bad)} non-kept cells carry a scored row")
            if not (rd / "scoring-plan" / p.name.replace(".plan.json", ".json")).exists():
                probs.append(f"{p}: no scoring-plan record")
    return probs


def _kept_view(plan: Plan, rows: list[dict], split: str) -> str:
    """What a score reads of a plan cache (stage/round.py plan_rows): kept rows that are not `excluded`, as JSON."""
    return json.dumps([r for r in plan.filter_rows(rows, split) if not r.get("excluded")], sort_keys=True, default=str)


def normalize(run: Path, apply: bool = False, backup: Path | None = None) -> list[dict]:
    """jh-l12-plancheck: the plan caches written before stage/round.py plan_kept_only (lineage 12 gen 0, 07:21Z: a
    non-kept cell's pre-plan result was cached as a row) get that row replaced by its `excluded` row, as plan_arm now
    writes it. Only non-kept, non-excluded rows change; what a score reads (kept, non-excluded rows) must stay byte
    identical or the file is refused. `apply`: each changed file is first copied (copy2) to `backup`/<path under RUN>
    (default RUN/scoring-plan/backup-plancheck-<UTC ts>/), then rewritten atomically with its mtime kept (the repeat
    gate's lastArmAt reads it). -> one record per plan cache: {file, rows, rewritten, kept_rows, backup}. Counts only."""
    import shutil  # noqa: PLC0415
    from stage import round as R  # noqa: PLC0415
    run = Path(run)
    plan = load(run)
    if plan is None or not plan.cuts:
        return []
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    bdir = Path(backup) if backup else run / "scoring-plan" / f"backup-plancheck-{ts}"
    out = []
    for rd in sorted((run / "rounds").glob("*")):
        for p in sorted((rd / "arms").glob("*.plan.json")):
            raw = p.read_bytes()
            rows = json.loads(raw)
            split = "guard" if "guard" in p.name else "dev"
            new = R.plan_kept_only(plan, rows, split)
            n = sum(1 for a, b in zip(rows, new) if a is not b)
            rec = {"file": str(p.relative_to(run)), "rows": len(rows), "rewritten": n,
                   "kept_rows": len(plan.filter_rows(rows, split)), "backup": None}
            if n and _kept_view(plan, rows, split) != _kept_view(plan, new, split):
                raise PlanError(f"scoring plan normalize: {p}: the kept rows would change: refused")
            if n and apply:
                st = p.stat()
                b = bdir / p.relative_to(run)
                b.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, b)
                if b.read_bytes() != raw:
                    raise PlanError(f"scoring plan normalize: backup {b} differs from {p}: refused")
                tmp = p.with_name(p.name + f".tmp.{os.getpid()}")
                tmp.write_text(json.dumps(new, indent=1, default=str))
                os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
                tmp.replace(p)
                rec["backup"] = str(b)
            out.append(rec)
    return out


def main(argv=None) -> int:
    import argparse  # noqa: PLC0415
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["expected", "check", "sha", "normalize"])
    ap.add_argument("--run")
    ap.add_argument("--exam")
    ap.add_argument("--apply", action="store_true", help="normalize: rewrite (with a backup); default: a dry run")
    ap.add_argument("--backup", help="normalize --apply: backup directory (default RUN/scoring-plan/backup-plancheck-<ts>)")
    ap.add_argument("file", nargs="?")
    a = ap.parse_args(argv)
    if a.cmd == "sha":
        print(sha256_file(Path(a.file)))
        return 0
    run = Path(a.run) if a.run else run_of_exam(a.exam or os.environ.get("JH_EXAM", ""))
    if run is None:
        print(json.dumps({"plan": None}))
        return 0
    if a.cmd == "expected":
        os.environ.pop("JH_SCORING_PLAN", None)
        plan = load(run)
        if plan is None:
            print(json.dumps({"plan": None}))
            return 0
        out = {"plan": str(plan.path), "sha256": plan.sha, "rules": plan.rules, "cuts": plan.cuts,
               "kept_file": str(getattr(plan, "kept_path", "")) or None, "kept_sha256": plan.kept_sha,
               "full": plan.full_counts()}
        if plan.cuts:
            out.update(plan.expected())
        print(json.dumps(out))
        return 0
    if a.cmd == "normalize":
        recs = normalize(run, apply=a.apply, backup=Path(a.backup) if a.backup else None)
        for r in recs:
            print(json.dumps(r))
        n = sum(r["rewritten"] for r in recs)
        print(f"scoring plan normalize {run}: {n} non-kept row(s) with a result in {sum(1 for r in recs if r['rewritten'])} "
              f"file(s) {'rewritten' if a.apply else 'to rewrite (dry run; --apply writes)'}")
        return 0
    probs = check(run)
    for p in probs:
        print(f"PROBLEM {p}")
    print(f"scoring plan check {run}: {'OK' if not probs else f'{len(probs)} problem(s)'}")
    return 2 if probs else 0


if __name__ == "__main__":
    raise SystemExit(main())
