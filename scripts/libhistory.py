#!/usr/bin/env python3
"""Git history of Jane's night libraries (docs/operations/library-history.md). Pure bookkeeping: reads run dirs and
the library store, writes only the bare repo, its scratch dir and the console index.

    libhistory.py sync      add every finished night not yet recorded, move tags and branches, rewrite the index
    libhistory.py show      one row per recorded library (base and night)
    libhistory.py diffstat [REF|ROUND ...]   `git diff --stat` of each night against its input library

One commit per night library Jane produced, shipped or kept, in night-finish order, parent = the night's INPUT library
(library_sha_in), so the history is a DAG rooted at the base/seed libraries. Commit dates are the night's finish time
and every tree is built from files only, so a rebuild from scratch gives the same hashes.

Refs (all ours; Jane never sees this repo):
  refs/nights/lineage-N/<round>   every night commit (the sync's key: run dir + round id + night index)
  refs/tags/shipped/lineage-N/<round>, refs/tags/base/<sha8>, refs/tags/adopted/lineage-N
  refs/heads/champion/lineage-N   the champion's first shipped night library, else the lineage's seed library
  refs/heads/main                 the newest lineage's champion

Trees: library/ + models/ (and anything else Jane left in lib/, minus caches) as Jane wrote it, `models.json` (path,
sha256, bytes, where on /data) for every model file, files over 1 MB by manifest only; NIGHT-REPORT.md unless it
fails the sealed check; lib-candidates/ when Jane kept one beside lib/. Never shift logs, frames or rehearsal cells.
A Rust library (D56: rust/Cargo.toml or library/build.json): rust/ (the sources) is the tree; the built module
(*.so) goes by sha256 in models.json only ("built": true), never as a blob; rust/target/ is skipped.

Environment: JH_ROOT (default /data/jane-hegemon); JH_LIBHISTORY_REPO, JH_LIBHISTORY_INDEX override the outputs.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

AUTHOR = ("Jane night runner", "jane-night@example.invalid")
COMMITTER = ("Hegemon bookkeeping", "hegemon-bookkeeping@example.invalid")
MAX_BLOB = 1_000_000                      # bytes; larger files are listed in models.json only
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", "shiftlogs", "frames", "rehearsals", "jobs"}
SKIP_SUFFIXES = (".pyc", ".pyo")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
LINEAGE_RE = re.compile(r"^lineage-(\d+)$")
NIGHT_SUFFIX = re.compile(r"\.n(\d+)$")

# Sealed check for night reports (train-side, written by Jane). A hit on any of these means exam material or the
# machinery behind the curtain reached the report: the report is left out of the tree (the commit says so, without
# quoting the words). Jane's own working words (the lab's digital twin, her own held-out checks) are not sealed.
SEALED_RES = [re.compile(p, re.IGNORECASE) for p in (
    r"\bF[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*-[0-9a-f]{8}\b",   # first-time held-out tokens
    r"\b9\d{5}\b",                                      # exam / Vault seed blocks
    r"\bT\d{3,4}\b",                                    # first-time task ids (tasks/tid.py TID)
    r"\bexams?\b", r"\breferee", r"\bhegemon", r"\blineage", r"\bvault\b", r"\bveil\b", r"\bdossier", r"\bcanary",
    r"\bharness", r"\brubric", r"\bbenchmark", r"\bbake-?offs?\b", r"\bfirst[-_]time\b", r"\bwithheld", r"\bsealed\b",
    r"\bisaac", r"\bmujoco", r"\bphysx", r"\bomniverse", r"\borblang", r"\bmjcf\b", r"\bsims?\b", r"\bsim_",
    r"\bheadless\b", r"\bepisod", r"\bperturb", r"\brandomi[sz]")]


def sealed_hits(text: str) -> int:
    return sum(len(r.findall(text)) for r in SEALED_RES)


# ------------------------------------------------------------------------------------------------ paths
def root() -> Path:
    return Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))


def repo_path() -> Path:
    return Path(os.environ.get("JH_LIBHISTORY_REPO") or root() / "library.git")


def index_path() -> Path:
    return Path(os.environ.get("JH_LIBHISTORY_INDEX") or root() / "library-index.json")


def scratch() -> Path:
    return root() / "libhistory" / "scratch"


# ------------------------------------------------------------------------------------------------ git
def git(*args: str, input: str | bytes | None = None, env: dict | None = None, check: bool = True,
        timeout: int = 120) -> str:
    e = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_DIR": str(repo_path()), "LC_ALL": "C", **(env or {})}
    e.pop("GIT_WORK_TREE", None)
    data = input.encode() if isinstance(input, str) else input
    r = subprocess.run(["git", *args], input=data, capture_output=True, env=e, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:3])}: rc {r.returncode}: {r.stderr.decode(errors='replace')[:400]}")
    return r.stdout.decode(errors="replace")


def ensure_repo() -> None:
    rp = repo_path()
    if not (rp / "HEAD").exists():
        rp.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "--bare", str(rp)], check=True, timeout=60,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        git("symbolic-ref", "HEAD", "refs/heads/main")
        git("config", "core.logAllRefUpdates", "always")
        git("config", "gc.auto", "0")
        (rp / "description").write_text("Jane's night libraries, one commit per night (jane-hegemon bookkeeping)\n")
        os.chmod(rp, 0o700)


def refs() -> dict[str, str]:
    out = git("for-each-ref", "--format=%(refname) %(objectname)")
    return dict(line.split(" ", 1) for line in out.splitlines() if line)


def iso_to_git(ts: str) -> str:
    return f"@{int(parse_ts(ts))} +0000"


def parse_ts(ts: str) -> float:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def fmt_ts(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def commit_tree(tree: str, parent: str | None, msg: str, ts: str) -> str:
    env = {"GIT_AUTHOR_NAME": AUTHOR[0], "GIT_AUTHOR_EMAIL": AUTHOR[1], "GIT_AUTHOR_DATE": iso_to_git(ts),
           "GIT_COMMITTER_NAME": COMMITTER[0], "GIT_COMMITTER_EMAIL": COMMITTER[1],
           "GIT_COMMITTER_DATE": iso_to_git(ts)}
    args = ["commit-tree", tree] + (["-p", parent] if parent else []) + ["-F", "-"]
    return git(*args, input=msg, env=env).strip()


# ------------------------------------------------------------------------------------------------ trees
def files_sha(d: Path, n: int = 8) -> str:
    """Same digest as night/run.py files_sha (8 hex) / night/spool.py tree_sha (12 hex)."""
    h = hashlib.sha256()
    for p in sorted(x for x in Path(d).rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:n]


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def is_rust(src: Path) -> bool:
    """D56 (lineage 4+): a Rust library dir (rust/ = the cargo workspace, library/build.json = the built module's
    manifest). Its tree holds the sources; the built module goes by sha256 in models.json, never as a blob."""
    return (Path(src) / "rust" / "Cargo.toml").is_file() or (Path(src) / "library" / "build.json").is_file()


def lib_files(src: Path) -> list[tuple[str, Path]]:
    """(tree path, file) for a library dir as Jane wrote it, minus caches and anything log-like (and, for a Rust
    library, minus rust/target/: build output)."""
    out = []
    rust_dir = Path(src) / "rust" if is_rust(src) else None
    for dp, dn, fn in os.walk(src):
        dn[:] = sorted(d for d in dn if d not in SKIP_DIRS and not (rust_dir is not None and Path(dp) == rust_dir
                                                                     and d == "target"))
        for n in sorted(fn):
            p = Path(dp) / n
            if n.endswith(SKIP_SUFFIXES) or not p.is_file():
                continue
            out.append((p.relative_to(src).as_posix(), p))
    return out


@dataclass
class TreeBuild:
    entries: dict[str, tuple[str, str]] = field(default_factory=dict)   # path -> (mode, blob sha)
    manifest: list[dict] = field(default_factory=list)
    large: int = 0
    built: int = 0

    def add_lib(self, src: Path, prefix: str = "") -> None:
        files = lib_files(src)
        rust = is_rust(src)
        for rel, p in files:
            st = p.stat()
            path = prefix + rel
            if rust and p.name.endswith(".so"):   # D56: the built module, by sha256 only (library/build.json has it too)
                self.manifest.append({"path": path, "sha256": sha256_file(p), "bytes": st.st_size,
                                      "where": str(p.resolve()), "committed": False, "built": True})
                self.built += 1
                continue
            if rel.startswith("models/") or st.st_size > MAX_BLOB:
                self.manifest.append({"path": path, "sha256": sha256_file(p), "bytes": st.st_size,
                                      "where": str(p.resolve()), "committed": st.st_size <= MAX_BLOB})
            if st.st_size > MAX_BLOB:
                self.large += 1
                continue
            self.add_file(path, p, mode="100755" if st.st_mode & stat.S_IXUSR else "100644")

    def add_file(self, path: str, p: Path, mode: str = "100644") -> None:
        self.entries[path] = (mode, git("hash-object", "-w", "--", str(p)).strip())

    def add_text(self, path: str, text: str) -> None:
        self.entries[path] = ("100644", git("hash-object", "-w", "--stdin", input=text).strip())

    def write(self, base_tree: str | None = None, drop_prefixes: tuple[str, ...] = ()) -> str:
        scratch().mkdir(parents=True, exist_ok=True)
        fd, idx = tempfile.mkstemp(prefix="index-", dir=scratch())
        os.close(fd)
        os.unlink(idx)
        env = {"GIT_INDEX_FILE": idx}
        try:
            if base_tree:
                git("read-tree", base_tree, env=env)
                for line in git("ls-files", "-z", env=env).split("\0"):
                    if line and line.startswith(drop_prefixes):
                        git("update-index", "--force-remove", "--", line, env=env)
            else:
                git("read-tree", "--empty", env=env)
            if self.manifest or not base_tree:
                self.add_text("models.json", json.dumps(sorted(self.manifest, key=lambda m: m["path"]), indent=1) + "\n")
            info = "".join(f"{m} {s}\t{p}\n" for p, (m, s) in sorted(self.entries.items()))
            if info:
                git("update-index", "--add", "--index-info", input=info, env=env)
            return git("write-tree", env=env).strip()
        finally:
            Path(idx).unlink(missing_ok=True)


# ------------------------------------------------------------------------------------------------ sources
@dataclass
class Night:
    lineage: int
    round: str              # round dir name, e.g. g2-bf504e7ff78ef53b.n1
    run_dir: Path
    nj: dict
    candidate: str
    night: int
    gen: int | None
    at: str
    digest: str | None
    label: str
    voided: str | None

    @property
    def key(self) -> str:
        return f"{self.run_dir}|{self.round}|{self.night}"

    @property
    def ref(self) -> str:
        return f"refs/nights/lineage-{self.lineage}/{self.round}"

    @property
    def night_dir(self) -> Path:
        return self.run_dir / "rounds" / self.round / "night"


def load_json(p: Path, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def lineage_dirs(base: Path) -> list[tuple[int, Path]]:
    out = []
    for d in sorted((base / "runs").glob("lineage-*")):
        m = LINEAGE_RE.match(d.name)
        if m and d.is_dir():
            out.append((int(m.group(1)), d))
    return sorted(out)


def candidate_label(run: Path, cand: str, gen: int | None) -> str:
    if cand.startswith("g0-"):
        c = load_json(run / "seed" / "candidate.json", {}) or {}
        return c.get("label") or "seed"
    for p in ([run / "gens" / f"gen-{gen}" / "cands" / cand / "candidate.json"] if gen is not None else []) + \
            sorted(run.glob(f"gens/gen-*/cands/{cand}/candidate.json")):
        c = load_json(p, {}) or {}
        if c.get("label"):
            return c["label"]
    st = load_json(run / "state.json", {}) or {}
    for m in st.get("memory") or []:
        if m.get("id") == cand and m.get("label"):
            return m["label"]
    return cand


def discover(base: Path) -> list[Night]:
    nights = []
    for n, run in lineage_dirs(base):
        events = []
        try:
            with open(run / "events.jsonl") as f:
                for line in f:
                    if '"dream-finished"' in line:
                        try:
                            events.append(json.loads(line))
                        except ValueError:
                            pass
        except OSError:
            pass
        st = load_json(run / "state.json", {}) or {}
        for nj_p in sorted((run / "rounds").glob("*/night/night.json")):
            nj = load_json(nj_p)
            if not isinstance(nj, dict) or "shipped" not in nj:
                continue
            rnd = nj_p.parent.parent.name
            m = NIGHT_SUFFIX.search(rnd)
            k = int(m.group(1)) if m else 0
            cand = nj.get("candidate") or NIGHT_SUFFIX.sub("", rnd)
            mtime = nj_p.stat().st_mtime
            evs = [e for e in events if e.get("candidate") == cand and int(e.get("night") or 0) == k
                   and e.get("valid") is not False]
            ev = min(evs, key=lambda e: abs(parse_ts(e["ts"]) - mtime)) if evs else None
            if ev and abs(parse_ts(ev["ts"]) - mtime) > 6 * 3600:
                ev = None
            g = ev.get("gen") if ev else None
            if not isinstance(g, int):
                mg = re.match(r"^g(\d+)-", cand)
                g = int(mg.group(1)) if mg else None
            void = None
            for vp in (run / "rounds" / rnd / "instrument-void.json", run / "rounds" / cand / "instrument-void.json"):
                v = load_json(vp)
                if isinstance(v, dict):
                    void = f"{v.get('reason', 'voided')} ({v.get('by', '?')}, {v.get('ts', '?')})"
                    break
            nights.append(Night(lineage=n, round=rnd, run_dir=run, nj=nj, candidate=cand, night=k, gen=g,
                                at=ev["ts"] if ev else fmt_ts(mtime),
                                digest=(ev or {}).get("examDigest") or st.get("examDigest"),
                                label=candidate_label(run, cand, g), voided=void))
    return sorted(nights, key=lambda x: (x.at, x.lineage, x.round))


# ------------------------------------------------------------------------------------------------ recorded state
@dataclass
class Recorded:
    by_key: dict[str, str] = field(default_factory=dict)       # night key -> commit
    by_lib: dict[str, str] = field(default_factory=dict)       # library content sha (8 hex) -> commit
    rows: list[dict] = field(default_factory=list)


def trailers(body: str) -> dict[str, str]:
    para = body.strip().split("\n\n")[-1]
    out = {}
    for line in para.splitlines():
        m = re.match(r"^([A-Za-z-]+): (.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def recorded() -> Recorded:
    r = Recorded()
    have = [v for k, v in refs().items() if k.startswith(("refs/nights/", "refs/tags/base/"))]
    if not have:
        return r
    out = git("log", "--no-walk=sorted", "--format=%H%x00%P%x00%cI%x00%B%x1e", *sorted(set(have)))
    for chunk in out.split("\x1e"):
        chunk = chunk.strip("\n")
        if not chunk:
            continue
        h, parents, at, body = chunk.split("\x00", 3)
        t = trailers(body)
        row = {"commit": h, "parent": parents.split()[0] if parents.strip() else None, "at": at, "trailers": t,
               "subject": body.splitlines()[0] if body else ""}
        r.rows.append(row)
        if t.get("Key"):
            r.by_key[t["Key"]] = h
        if t.get("Library") and (t.get("Shipped") == "yes" or t.get("Kind") == "base"):
            r.by_lib.setdefault(t["Library"], h)
    return r


# ------------------------------------------------------------------------------------------------ commits
def base_commit(lib_dir: Path, sha8: str, why: str, rec: Recorded) -> str:
    if sha8 in rec.by_lib:
        return rec.by_lib[sha8]
    tb = TreeBuild()
    if lib_dir.is_dir():
        tb.add_lib(lib_dir)
        on_disk = files_sha(lib_dir)
        mt = min((p.stat().st_mtime for _, p in lib_files(lib_dir)), default=time.time())
    else:
        on_disk, mt = None, 0.0
    tree = tb.write()
    note = "" if on_disk == sha8 else (f"\nNote: {lib_dir} hashes to {on_disk} now, not {sha8}: the tree is what is "
                                       f"on disk today." if on_disk else f"\nNote: {lib_dir} is gone; empty tree.")
    msg = (f"base library {sha8}: {why}\n\nThe library a night started from, as stored at {lib_dir} "
           f"(first seen: {why}).{note}\n\nKind: base\nLibrary: {sha8}\nSource: {lib_dir}\n")
    c = commit_tree(tree, None, msg, fmt_ts(mt))
    git("update-ref", f"refs/tags/base/{sha8}", c)
    rec.by_lib[sha8] = c
    return c


def night_message(n: Night, source: str, kind: str, report_note: str, tb: TreeBuild) -> str:
    nj = n.nj
    reh = nj.get("rehearsal") or {}
    w, l = int(reh.get("wins") or 0), int(reh.get("losses") or 0)
    rs = nj.get("rehearsals") or []
    shipped = bool(nj.get("shipped"))
    subj = (f"lineage {n.lineage} gen {n.gen if n.gen is not None else '?'} {n.label} night {n.night}: "
            f"{'shipped' if shipped else 'kept'} ({w}\u2212{l} \u00d7{len(rs)})")
    lines = [subj, "",
             f"Candidate: {n.candidate} ({n.label})",
             f"Round: {n.round}",
             f"Library: {nj.get('library_sha_in')} -> {nj.get('library_sha_out')} (version {nj.get('version_out')})",
             f"Tree: {source}" + ("" if kind != "none" else " (no new library: only the night report changed)"),
             f"Ship reason: {nj.get('ship_reason')}"]
    if shipped and nj.get("shipped_is_final") is False:
        lines.append(f"Jane's final workspace library ({nj.get('final_workspace_lib_sha')}) differs from the shipped "
                     f"one: she kept editing after the rehearsal that shipped.")
    lines.append(f"Rehearsals ({len(rs)}; the last counting one decides):")
    for r in rs:
        cut = " cut-off at the night's end, not counted" if (r.get("cutoff") or r.get("status") == "cutoff") else ""
        err = f" error: {r.get('error')}" if r.get("error") else ""
        score = (f": W {r.get('wins')} L {r.get('losses')} paired {r.get('paired')}"
                 if r.get("wins") is not None else "")
        lines.append(f"  {r.get('n')}. {r.get('id')} {r.get('status')}{score} orders {r.get('orders')}"
                     f"{' lib ' + str(r['sha']) if r.get('sha') else ''}{cut}{err}")
    if not rs:
        lines.append("  (none)")
    lines += [f"Night: {nj.get('usd')} usd (llm {nj.get('llm_usd')}, rehearsals {nj.get('rehearsal_usd')}), "
              f"wall {round((nj.get('wall_s') or 0) / 60)} min",
              f"Exam digest: {n.digest}",
              f"Run dir: {n.night_dir}",
              f"Night report: {report_note}"]
    if tb.large:
        lines.append(f"Large files (models.json only, not committed): {tb.large}")
    if tb.built:
        lines.append(f"Built module(s) (models.json by sha256 only, never committed; the Rust sources are in rust/): "
                     f"{tb.built}")
    if n.voided:
        lines.append(f"Voided round: {n.voided}")
    lines += ["", f"Lineage: {n.lineage}", f"Gen: {n.gen if n.gen is not None else '?'}", f"Candidate: {n.candidate}",
              f"Round: {n.round}", f"Night: {n.night}", f"Shipped: {'yes' if shipped else 'no'}"]
    if n.voided:
        lines.append("Voided: yes")
    lines += [f"W: {w}", f"L: {l}", f"Library: {nj.get('library_sha_out') if shipped else 'kept'}",
              "Kind: night", f"Key: {n.key}"]
    return "\n".join(lines) + "\n"


def record_night(n: Night, rec: Recorded, base: Path) -> str:
    nj = n.nj
    sha_in = str(nj.get("library_sha_in") or "unknown")
    parent = rec.by_lib.get(sha_in) or base_commit(Path(nj.get("library_in") or base / "libs" / "base-r1"), sha_in,
                                                   f"input of lineage {n.lineage} {n.round}", rec)
    ws = n.night_dir / "workspace"
    tb = TreeBuild()
    kind, source = "kept", f"{ws / 'lib'} (Jane's final workspace library, not shipped)"
    if nj.get("shipped") and Path(nj.get("library_out") or "").is_dir():
        kind, source = "shipped", f"{nj['library_out']} (the shipped library)"
        tb.add_lib(Path(nj["library_out"]))
    elif (ws / "lib").is_dir() and revised(n):
        tb.add_lib(ws / "lib")
    else:
        kind, source = "none", f"{nj.get('library_in')} (input library)"
    if (ws / "lib-candidates").is_dir():
        tb.add_lib(ws / "lib-candidates", prefix="lib-candidates/")
    rp = n.night_dir / "report.md"
    report = rp.read_text(errors="replace") if rp.is_file() else ""
    hits = sealed_hits(report) if report else 0
    if not report:
        report_note = "none"
    elif hits:
        report_note = f"left out (sealed check: {hits} hit(s))"
    else:
        report_note = "NIGHT-REPORT.md"
        tb.add_text("NIGHT-REPORT.md", report)
    if kind == "none":
        tree = tb.write(base_tree=git("rev-parse", f"{parent}^{{tree}}").strip(),
                        drop_prefixes=("NIGHT-REPORT.md", "lib-candidates/"))
    else:
        tree = tb.write()
    c = commit_tree(tree, parent, night_message(n, source, kind, report_note, tb), n.at)
    git("update-ref", n.ref, c)
    rec.by_key[n.key] = c
    if nj.get("shipped") and nj.get("library_sha_out"):
        rec.by_lib.setdefault(str(nj["library_sha_out"]), c)
    return c


def revised(n: Night) -> bool:
    """Did Jane write a library of her own tonight? New files beyond her working copy of the input, a rehearsed
    snapshot, or a candidate kept beside lib/."""
    nj = n.nj
    ws = n.night_dir / "workspace"
    copy = ((nj.get("workspace") or {}).get("library_copy")) or {}
    initial = {f"library/{p}" for p in copy.get("py") or []} | {f"models/{p}" for p in copy.get("models") or []} \
        | {"library/__init__.py"}
    now = {rel for rel, _ in lib_files(ws / "lib")}
    if now - initial:
        return True
    if any((r.get("orders") or 0) > 0 and r.get("sha") for r in nj.get("rehearsals") or []):
        return True
    return (ws / "lib-candidates").is_dir() and any((ws / "lib-candidates").iterdir())


# ------------------------------------------------------------------------------------------------ refs
def seed_library(run: Path, nights: list[Night]) -> tuple[Path, str] | None:
    sj = load_json(run / "seed-library.json")
    if isinstance(sj, dict) and sj.get("library_sha"):
        d = run / "seed-library"
        return (d if d.is_dir() else Path(sj.get("library") or d)), str(sj["library_sha"])
    seed = [x for x in nights if x.run_dir == run and x.candidate.startswith("g0-")] or \
           [x for x in nights if x.run_dir == run]
    if seed:
        nj = seed[0].nj
        return Path(nj.get("library_in") or ""), str(nj.get("library_sha_in"))
    return None


def move_refs(base: Path, nights: list[Night], rec: Recorded) -> dict:
    cur = refs()
    moved = []

    def set_ref(name: str, c: str) -> None:
        if cur.get(name) != c:
            git("update-ref", "-m", "libhistory sync", name, c)
            moved.append(name)
            cur[name] = c

    for n in nights:
        c = rec.by_key.get(n.key)
        if c and n.nj.get("shipped"):
            set_ref(f"refs/tags/shipped/lineage-{n.lineage}/{n.round}", c)
    champs = {}
    for ln, run in lineage_dirs(base):
        st = load_json(run / "state.json", {}) or {}
        champ = ((st.get("champion") or {}).get("id")) or ""
        mine = [n for n in nights if n.lineage == ln]
        first_ship = next((rec.by_key[n.key] for n in mine if n.candidate == champ and n.nj.get("shipped")
                           and n.key in rec.by_key), None)
        c = first_ship
        if c is None:
            sl = seed_library(run, mine)
            if sl is None:
                continue
            c = rec.by_lib.get(sl[1]) or base_commit(sl[0], sl[1], f"seed library of lineage {ln}", rec)
        champs[ln] = c
        set_ref(f"refs/heads/champion/lineage-{ln}", c)
        ended = load_json(run / "ended.json", {}) or {}
        if ended.get("adopted") is True:
            set_ref(f"refs/tags/adopted/lineage-{ln}", c)
    if champs:
        set_ref("refs/heads/main", champs[max(champs)])
    return {"moved": moved, "champions": champs}


# ------------------------------------------------------------------------------------------------ index
def build_index(base: Path) -> list[dict]:
    rec = recorded()
    cur = refs()
    tags_by_commit: dict[str, list[str]] = {}
    for name, c in cur.items():
        if name.startswith(("refs/tags/", "refs/heads/")):
            tags_by_commit.setdefault(c, []).append(name.split("/", 2)[2])
    rows = []
    for r in rec.rows:
        t = r["trailers"]
        stat_ = shortstat(r["parent"], r["commit"])
        rows.append({
            "commit": r["commit"], "parent": r["parent"], "kind": t.get("Kind"),
            "lineage": int(t["Lineage"]) if t.get("Lineage", "").isdigit() else None,
            "gen": int(t["Gen"]) if t.get("Gen", "").isdigit() else None,
            "candidate": t.get("Candidate"), "round": t.get("Round"),
            "night": int(t["Night"]) if t.get("Night", "").isdigit() else None,
            "shipped": t.get("Shipped") == "yes" if t.get("Kind") == "night" else None,
            "adopted": any(x.startswith("adopted/") for x in tags_by_commit.get(r["commit"], [])),
            "voided": t.get("Voided") == "yes",
            "w": int(t["W"]) if t.get("W", "").isdigit() else None,
            "l": int(t["L"]) if t.get("L", "").isdigit() else None,
            "library": t.get("Library"), "subject": r["subject"], "refs": sorted(tags_by_commit.get(r["commit"], [])),
            **stat_, "at": r["at"].replace("+00:00", "Z")})
    rows.sort(key=lambda x: (x["at"], x["lineage"] or 0, x["round"] or ""))
    return rows


def shortstat(parent: str | None, commit: str) -> dict:
    out = git("diff", "--shortstat", parent or EMPTY_TREE, commit).strip()
    g = lambda pat: int(m.group(1)) if (m := re.search(pat, out)) else 0
    return {"files_changed": g(r"(\d+) files? changed"), "insertions": g(r"(\d+) insertions?"),
            "deletions": g(r"(\d+) deletions?")}


def write_index(rows: list[dict]) -> None:
    p = index_path()
    old = load_json(p, {}) or {}
    if old.get("rows") == rows:      # unchanged: keep the file byte-identical (no new archive version)
        return
    doc = {"repo": str(repo_path()), "updated": fmt_ts(time.time()),
           "doc": "https://jane-hegemon.docs.example.internal/operations/library-history/", "rows": rows}
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=1) + "\n")
    os.replace(tmp, p)


# ------------------------------------------------------------------------------------------------ commands
def cmd_sync(args) -> int:
    base = root()
    (base / "libhistory").mkdir(parents=True, exist_ok=True)
    with open(base / "libhistory" / "sync.lock", "w") as lk:
        try:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("libhistory: another sync holds the lock; skipping")
            return 0
        ensure_repo()
        rec = recorded()
        nights = discover(base)
        added = []
        for n in nights:
            if n.key in rec.by_key:
                continue
            added.append((n, record_night(n, rec, base)))
        res = move_refs(base, nights, rec)
        rows = build_index(base)
        write_index(rows)
    for n, c in added:
        print(f"+ {c[:10]} lineage-{n.lineage} {n.round} {'shipped' if n.nj.get('shipped') else 'kept'}")
    print(f"libhistory: {len(added)} night(s) added, {len(nights)} known, {len(rows)} commits indexed; "
          f"refs moved: {len(res['moved'])}")
    return 0


def cmd_show(args) -> int:
    p = index_path()
    rows = (load_json(p, {}) or {}).get("rows") or build_index(root())
    print(f"{'at':20} {'L':>2} {'gen':>3} {'n':>2} {'round':28} {'what':8} {'W-L':>6} {'files':>5} {'+':>5} {'-':>5} "
          f"commit      refs")
    for r in rows:
        what = "base" if r["kind"] == "base" else ("shipped" if r["shipped"] else "kept") + ("*" if r["voided"] else "")
        wl = f"{r['w']}-{r['l']}" if r.get("w") is not None else ""
        print(f"{r['at']:20} {r['lineage'] or '':>2} {'' if r['gen'] is None else r['gen']:>3} "
              f"{'' if r['night'] is None else r['night']:>2} {(r['round'] or r['library'] or ''):28} {what:8} {wl:>6} "
              f"{r['files_changed']:>5} {r['insertions']:>5} {r['deletions']:>5} {r['commit'][:10]}  "
              f"{' '.join(r['refs'])}")
    print("(* = voided round)")
    return 0


def cmd_diffstat(args) -> int:
    cur = refs()
    targets = []
    for a in args.refs or []:
        hits = [v for k, v in cur.items() if k.endswith("/" + a)]
        targets.append(hits[0] if hits else a)
    if not targets:
        targets = [r["commit"] for r in build_index(root()) if r["kind"] == "night"]
    for c in targets:
        print(git("log", "-1", "--format=== %h %s", c).rstrip())
        parent = git("rev-list", "--parents", "-n", "1", c).split()[1:2]
        print(git("diff", "--stat=120", parent[0] if parent else EMPTY_TREE, c).rstrip() or "  (no change)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync").set_defaults(fn=cmd_sync)
    sub.add_parser("show").set_defaults(fn=cmd_show)
    d = sub.add_parser("diffstat")
    d.add_argument("refs", nargs="*", help="commits, refs or round ids (default: every night)")
    d.set_defaults(fn=cmd_diffstat)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
