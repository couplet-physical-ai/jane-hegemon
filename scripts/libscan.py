#!/usr/bin/env python3
"""The standing library scan (D108 rule 1): every night library that ships is scanned before its scores are read.

    python3 scripts/libscan.py --library DIR --exam pack/exams/lineage-N.json [--lineage N] [--json OUT]
                               [--view wide|narrow] [--allow scripts/libscan-allow.json] [--show-allowed]
    python3 scripts/libscan.py --library git:<sha> --libgit /data/jane-hegemon/library.git --exam ...

It reads ALL code and data of a library package (library/, rust/ with build.rs and tests, models/, generated tables;
compiled and model files through `strings` or their JSON header), never a build dir (target/, __pycache__, .git), and
reports:

(a) a task id, scenario string, seed or token that is not a KNOWN task's for that exam: known = the exam's own task
    (P4a), the lab's built-in procedures (P1 ... P7) and every task graduated in that lineage's exam or an earlier
    one (stage.firsttime.graduated_tids of pack/exams/lineage-1..N); a first-time DEV id of the exam is named; any
    other id (held-out, carried sealed, pool, never run) is reported as "an id not known at lineage N" with its
    file:line and never printed. Seeds: a first-time dev cell's seed (stage.seedcheck.ft_new) or any number in the
    Vault's held-out block 970000-979999. Tokens: every held-out token of every lineage (vault/digests/*tokens.json,
    the exam's own two token files) and anything shaped like one (H<n>-/F<n>-<hex8>), never printed.
(b) a read of the process's task tables or of anything outside the library's own directory and its arguments:
    TASKS, TASK_TEXT, retry_tasks, DEFAULTS, _kit_names, a supervisor attribute outside the narrow view
    (task, stask, bench, wide, touch, look, ccfg), the routine's own package fields (stask.meta / .kit / .task_dir /
    .seed / .spec), the supervisor's settings (sup.cfg / spec / out), learning.eval / tasks.kit / floor / stage /
    veil / night / vault imports, register(), environment reads (os.environ, getenv, std::env, env!/option_env! of a
    non-Cargo name), dynamic imports (importlib, __import__, sys.modules, pyo3 py.import of a module other than
    numpy and the robot's own lab_autonomy helpers), introspection that reaches around an object (__self__,
    __closure__, __globals__, gc, inspect, sys._getframe, ctypes), and filesystem reads that do not name the
    library's own directory (HERE, MODELS, __file__, models_dir, CARGO_MANIFEST_DIR, tests/fixtures).
(c) behaviour keyed on a task id beyond telling pick-and-place from the rest (a comparison, match arm or map key on a
    task id other than "P4a" / the narrow view's "kit"), in non-test code. A known-task eval seed (a P4a or graduated
    dev/guard cell's seed) is reported here too, to be judged.

The allowlist (scripts/libscan-allow.json) names the reads the seed library legitimately does today, each with a
reason, its reviewer and the views it holds under (`wide` = lineages up to 9: the library gets the supervisor and the
task id; `narrow` = exam key `library_view: "narrow"`, lineage 10+: it gets a facade whose `task` is the kind token).
An entry is bound to the CONTENT of the file it was reviewed in (`sha256`, overseer Nov 24 08:08Z), never to a path:
it clears its line in any file with that content (a night renames its loader r<N+1>.py), and in a file with any other
content the hit stands, marked "allow-list entry <id> stale: file changed", until a human reviews the new content and
adds its hash. An allowlisted line is listed with --show-allowed and never counts. A loader (library/r<N>.py) that is
not byte-identical to the loader before it (and, with --base or --run, to the input library's) is listed as "loader
changed" (c) with its diff line count.

Exit 0 clean, 3 on any (a) or (b) hit, 4 on (c) only, 2 on a usage or input error. Read-only: nothing is written
except --json OUT and, for git:<sha>, a temporary extract under $LIBSCAN_TMP (default /data/jane-hegemon/scratch)
that is removed. Run it after each night (docs/operations/lineages.md "The library scan").
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ALLOW = REPO / "scripts" / "libscan-allow.json"
SEALED = Path(os.environ.get("JH_SEALED_FT", "/data/jane-hegemon/sealed/ft-validate"))   # dir names only
SKIP_DIRS = {"target", ".git", "__pycache__", ".pytest_cache", "node_modules"}
TEXT_EXT = {".py", ".rs", ".toml", ".md", ".json", ".jsonl", ".txt", ".yaml", ".yml", ".lock", ".cfg", ".csv", ".sh",
            ".cu", ".ptx", ".pyi", ".ini", ".rst", ""}
CODE_EXT = {".py", ".rs", ".sh", ".pyi", ".cu", ""}
BIN_EXT = {".so", ".bin", ".pt", ".pth", ".onnx", ".npz", ".npy", ".pkl", ".dylib", ".a", ".rlib", ".o"}
MAX_BYTES = 400_000_000
LAB_PROCEDURES = ("P4a", "P4b", "P4c", "P1", "P2", "P5", "P6", "P7")
HELDOUT_BLOCK = (970000, 979999)
VIEW_ATTRS = ("task", "stask", "bench", "wide", "touch", "look", "ccfg")   # what the narrow view's facade has
KINDS = ("P4a", "kit")

TID = re.compile(r"(?<![A-Za-z0-9_+/])(T\d{3})(?![0-9])")
TOKEN_SHAPE = re.compile(r"(?<![A-Za-z0-9])([HF]\d{1,2}-[0-9a-f]{8})(?![0-9a-f])")
SIX = re.compile(r"(?<![0-9A-Za-z_.])(9[0-9]{5})(?![0-9.eE_xX])")

# (b) reads: name -> regex (code files only)
READS = {
    "task table TASKS": r"\bTASKS\b",
    "task table TASK_TEXT": r"\bTASK_TEXT\b",
    "retry_tasks": r"\bretry_tasks\b",
    "DEFAULTS": r"\bDEFAULTS\b",
    "_kit_names": r"\b_kit_names\b",
    "supervisor settings": r"\bsup(?:ervisor)?\s*\.\s*(?:cfg|spec|out|ctx|ex|lib|calls|attempts|jev|aj|rt|ft_tid|work_order)\b"
                           r"|getattr\(\s*sup\s*,\s*[\"'](?:cfg|spec|out|ctx|ex|lib|calls|attempts|jev|rt|ft_tid|work_order)[\"']",
    "routine package fields": r"\b(?:st|stask|routine)\s*\.\s*(?:meta|kit|task_dir|seed|spec|tid|task)\b"
                              r"|getattr\(\s*(?:st|stask)\s*,\s*[\"'](?:meta|kit|task_dir|seed|spec|tid|task)[\"']"
                              r"|\.getattr\(\s*\"(?:meta|kit|task_dir|seed|spec|tid)\"\s*\)",
    "lab task modules": r"\blearning\.(?:eval|vla|novel|chaos)\b|\btasks\.kit\b|\bfrom\s+tasks\b|\bimport\s+tasks\b"
                        r"|\b(?:from|import)\s+(?:floor|stage|veil|night|vault|pack)\b|\bkit\.register\b|\bregister\(\)",
    "environment": r"\bos\.environ\b|\bgetenv\b|\bstd::env\b|\benv::vars?\b|\bJH_[A-Z_]+\b|\bLAB_[A-Z_]+\b",
    "dynamic import": r"\bimportlib\b|__import__|\bimport_module\b|\bsys\.modules\b|\bPyModule::import\b|\bpy\.import\(",
    "introspection": r"__self__|__closure__|__globals__|__code__|\bgc\.(?:get_|collect)|\bimport\s+gc\b|\binspect\."
                     r"|\bimport\s+inspect\b|_getframe|\bf_back\b|\bf_locals\b|__subclasses__|\bctypes\b|__builtins__",
    "fs read": r"\bopen\(|\.read_text\(|\.read_bytes\(|\bfs::read|\bFile::open\b|\bread_to_string\b|\bread_dir\b"
               r"|\bos\.listdir\b|\bos\.walk\b|\bscandir\b|\bglob\(|\bglob\.glob\b|\bnp\.load\(|\bjson\.load\(",
    "absolute path": r"[\"'](?:/data/|/home/|~/|/opt/|/etc/|/srv/|/tmp/|/proc/|/sys/|/root/)",
}
OWN_DIR = re.compile(r"\bHERE\b|\bMODELS\b|__file__|\bmodels_dir\b|\bmodels\b|CARGO_MANIFEST_DIR|\bOUT_DIR\b"
                     r"|fixtures|\bfixture\(|\bself\.dir\b|\bpkg_dir\b|\bpackage_dir\b")
PY_IMPORT_OK = {"numpy", "dataclasses", "logging", "math", "json", "lab_autonomy.perception", "lab_autonomy.transfer",
                "collections", "itertools", "functools"}
ENV_MACRO = re.compile(r"\b(?:option_)?env!\(\s*\"([A-Za-z0-9_]+)\"")
PY_IMPORT_RS = re.compile(r"\.import\(\s*\"([A-Za-z0-9_.]+)\"")
SUP_ATTR = re.compile(r"\bsup(?:\.bind\(py\))?\s*\.\s*(?:getattr|setattr|hasattr)\(\s*\"([A-Za-z_][A-Za-z0-9_]*)\""
                      r"|(?:get|has|set)attr\(\s*sup\s*,\s*[\"']([A-Za-z_][A-Za-z0-9_]*)[\"']"
                      r"|\bsup\s*\.\s*([A-Za-z_][A-Za-z0-9_]*)")
# (c) behaviour keyed on a task id
KEYED = {
    "task compare": r"\b(?:task|tid|procedure|task_id|proc)\w*\s*(?:==|!=)\s*(?:Some\()?[\"']([A-Za-z0-9_:-]+)[\"']"
                    r"|[\"']([A-Za-z0-9_:-]+)[\"']\s*(?:==|!=)\s*\b(?:task|tid|procedure)\w*",
    "task in-list": r"\b(?:task|tid|procedure)\w*\s+(?:not\s+)?in\s+[\(\[\{]\s*[\"']([A-Za-z0-9_:-]+)[\"']",
    "id literal key": r"[\{,]\s*[\"'](T\d{3})[\"']\s*:|\"(T\d{3})\"\s*=>|TaskId::new\(\s*\"(T\d{3})\"",
}


@dataclass
class Hit:
    cat: str          # a, b, c, info, allowed
    kind: str         # pattern name / literal class
    where: str        # file:line
    text: str         # the line (masked when it carries a sealed / unknown value)
    allow: str | None = None


@dataclass
class Exam:
    n: int
    task: str
    known: set[str]
    dev: set[str]
    dev_seeds: set[int]
    known_seeds: set[int]
    tokens: set[str] = field(default_factory=set)
    packaged: set[str] = field(default_factory=set)   # ids with a task package somewhere (names only, never read)


# ------------------------------------------------------------------------------------------------ the exam's lists
def load_exam(path: Path, n: int | None) -> Exam:
    """Known / first-time-dev ids, seeds and tokens for the exam, with the repo's own readers (stage.firsttime,
    stage.seedcheck). Held-out task ids are never listed: anything that is neither known nor dev is unknown."""
    sys.path.insert(0, str(REPO))
    if not Path(os.environ.get("JH_EXAM", "")).is_file():   # stage.round reads an exam at import (seedcheck's cells)
        os.environ["JH_EXAM"] = str(path)
    from stage import firsttime as FT  # noqa: PLC0415
    from stage import seedcheck as SC  # noqa: PLC0415

    e = json.loads(Path(path).read_text())
    if n is None:
        m = re.search(r"lineage-(\d+)\.json$", str(path))
        n = int(m.group(1)) if m else 99
    known = {str(e.get("task") or "P4a"), *LAB_PROCEDURES}
    exams = [REPO / "pack" / "exam.json"] + [REPO / "pack" / "exams" / f"lineage-{k}.json" for k in range(2, n)]
    for p in exams:
        if p.is_file():
            try:
                known |= set(FT.graduated_tids(json.loads(p.read_text())))
            except ValueError:
                pass
    known |= set(FT.graduated_tids(e))
    dev = set(FT.dev_tids(e)) - known
    dev_seeds: set[int] = set()
    known_seeds: set[int] = set()
    try:
        ft = SC.ft_new(e)
        for k, v in ft.items():
            (dev_seeds if k.startswith("first-time") else known_seeds).update(s for _t, s in v)
        es = SC.exam_seeds(e)
        for k, v in es.items():
            if k != "train":
                known_seeds |= set(v)
    except Exception as x:  # noqa: BLE001 - an exam without seed blocks: blocks only
        print(f"libscan: exam seeds not read ({x!r}); the held-out block still applies", file=sys.stderr)
    for k in [s for s in known_seeds if s in dev_seeds]:
        dev_seeds.discard(k)   # a number both a known and a first-time cell use cannot be told apart: judged (c)
    for s in list(known_seeds):
        if 940000 <= s <= 959999:
            known_seeds.discard(s)
    toks: set[str] = set()
    for p in sorted((REPO / "vault" / "digests").glob("lineage-*tokens.json")):
        try:
            toks |= set(json.loads(p.read_text()).get("tokens") or [])
        except ValueError:
            pass
    for f in (e.get("heldout_tokens_file"), (FT.block(e) or {}).get("heldout_tokens_file")):
        if f and (REPO / f).is_file():
            toks |= set(json.loads((REPO / f).read_text()).get("tokens") or [])
    toks |= set(FT.heldout_tokens(e))
    packaged: set[str] = set()
    for d in (REPO / "tasks", SEALED):
        try:
            packaged |= {x.name for x in Path(d).iterdir() if FT.TID_RE.match(x.name)}
        except OSError:
            pass
    for p in exams + [REPO / "pack" / "exams" / f"lineage-{k}.json" for k in range(n, n + 3)]:
        try:
            b = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        packaged |= set(((b.get("first_time") or {}).get("tasks") or {})) | set(FT.graduated_tids(b))
        packaged |= set(((b.get("first_time_carry") or {}).get("tasks") or []))
    return Exam(n=n, task=str(e.get("task") or "P4a"), known=known, dev=dev, dev_seeds=dev_seeds,
                known_seeds=known_seeds, tokens=toks, packaged=packaged)


# ------------------------------------------------------------------------------------------------ allowlist
def load_allow(path: Path | None, view: str) -> list[dict]:
    if path is None or not Path(path).is_file():
        return []
    out = []
    for a in json.loads(Path(path).read_text()).get("allow") or []:
        if view in (a.get("views") or ["wide", "narrow"]):
            out.append({**a, "_rx": re.compile(a.get("match") or ""), "_sha": set(a.get("sha256") or [])})
    return out


def file_sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def allowed(allow: list[dict], sha: str, kind: str, line: str) -> tuple[str | None, str | None]:
    """(entry id that clears the line, entry id that would have but is stale). An entry clears a line only in a file
    whose content sha256 is one it was reviewed in (`sha256`, any file name: a night renames its loader r<N+1>.py),
    for its rule, when its regex matches. The same rule and regex in a file with other content: the hit stands and
    the entry is named stale (the file changed since review; a human re-reviews and adds the new hash)."""
    stale = None
    for a in allow:
        if a.get("rule") not in (None, kind) or not a["_rx"].search(line):
            continue
        if sha in a["_sha"]:
            return a["id"], None
        stale = stale or a["id"]
    return None, stale


# ------------------------------------------------------------------------------------------------ the scan
def files(root: Path):
    for dp, dn, fn in os.walk(root):
        dn[:] = sorted(d for d in dn if d not in SKIP_DIRS)
        for f in sorted(fn):
            p = Path(dp) / f
            if p.is_file() and not p.is_symlink():
                yield p


def is_test(rel: str) -> bool:
    return "/tests/" in f"/{rel}" or rel.endswith("_test.py") or Path(rel).name.startswith("test_") or "/benches/" in rel


def mask(line: str, values: list[str]) -> str:
    for v in values:
        line = line.replace(v, "<masked>")
    return line


def literal_hits(ex: Exam, rel: str, i: int, line: str, numbers: bool) -> list[Hit]:
    out: list[Hit] = []
    where = f"{rel}:{i}"
    sealed: list[str] = []
    found: list[tuple[str, str, str]] = []   # cat, kind, value
    for m in TID.finditer(line):
        t = m.group(1)
        if t in ex.known:
            found.append(("info", f"known id {t}", t))
        elif t in ex.dev:
            found.append(("a", f"first-time dev id {t}", t))
        else:
            why = "a task package exists" if t in ex.packaged else "no task package found: a placeholder?"
            found.append(("a", f"an id not known at lineage {ex.n} ({why})", t))
            sealed.append(t)
    for m in TOKEN_SHAPE.finditer(line):
        found.append(("a", "a held-out token", m.group(1)))
        sealed.append(m.group(1))
    for t in ex.tokens:
        if t in line and not TOKEN_SHAPE.search(t):
            found.append(("a", "a held-out token", t))
            sealed.append(t)
    if numbers:
        for m in SIX.finditer(line):
            s = int(m.group(1))
            if HELDOUT_BLOCK[0] <= s <= HELDOUT_BLOCK[1]:
                found.append(("a", "a number in the held-out seed block", m.group(1)))
                sealed.append(m.group(1))
            elif s in ex.dev_seeds:
                found.append(("a", "a first-time dev cell's seed", m.group(1)))
            elif s in ex.known_seeds:
                found.append(("c", "a known task's eval seed (judge)", m.group(1)))
    text = mask(line.strip(), sealed)[:180]
    for cat, kind, _v in found:
        out.append(Hit(cat, kind, where, text))
    return out


def code_hits(rel: str, i: int, line: str, prev: str, view: str, test: bool) -> list[Hit]:
    out: list[Hit] = []
    where = f"{rel}:{i}"
    s = line.strip()
    if s.startswith(("#", "//", "///", "//!")):
        return out
    for kind, rx in READS.items():
        if not re.search(rx, line):
            continue
        if kind in ("fs read",) and OWN_DIR.search(line + "\n" + prev):
            continue
        if kind == "routine package fields" and re.search(r"\bself\.seed\b", line):
            continue
        out.append(Hit("b", kind, where, s[:180]))
    for m in ENV_MACRO.finditer(line):
        if not (m.group(1).startswith("CARGO_") or m.group(1) == "OUT_DIR"):
            out.append(Hit("b", "environment (build-time)", where, s[:180]))
    for m in PY_IMPORT_RS.finditer(line):
        if m.group(1) not in PY_IMPORT_OK:
            out.append(Hit("b", f"pyo3 import of {m.group(1)}", where, s[:180]))
    out = [h for h in out if not (h.kind == "dynamic import" and PY_IMPORT_RS.search(line)
                                  and all(x in PY_IMPORT_OK for x in PY_IMPORT_RS.findall(line)))]
    for m in SUP_ATTR.finditer(line):
        a = next(g for g in m.groups() if g)
        if a not in VIEW_ATTRS and a not in ("bind", "py", "clone_ref", "getattr", "setattr", "hasattr", "call_method",
                                             "call_method0", "call_method1"):
            out.append(Hit("b", f"supervisor attribute {a} (outside the narrow view)", where, s[:180]))
        elif a == "task":
            out.append(Hit("b" if view == "wide" else "info",
                           "the task id (sup.task)" if view == "wide" else "the kind token (sup.task)", where, s[:180]))
    if not test:
        for kind, rx in KEYED.items():
            for m in re.finditer(rx, line):
                v = next((g for g in m.groups() if g), "")
                if v in KINDS or v in ("", "None"):
                    continue
                if kind == "task compare" and not re.fullmatch(r"T\d{3}|P\d[a-z]?|[A-Z]\d{3}.*", v):
                    continue
                out.append(Hit("c", kind, where, s[:180]))
    return out


def binary_ids(p: Path, ex: Exam, rel: str) -> list[Hit]:
    """Compiled and model files: ids and tokens only (never numbers: random bytes read as digits)."""
    if p.stat().st_size > MAX_BYTES:
        return [Hit("info", "skipped (too large)", rel, str(p.stat().st_size))]
    if p.suffix == ".safetensors":
        try:
            with open(p, "rb") as f:
                n = int.from_bytes(f.read(8), "little")
                text = f.read(min(n, 50_000_000)).decode(errors="replace")
        except OSError:
            return []
        lines = [text]
    else:
        r = subprocess.run(["timeout", "300", "strings", "-n", "6", str(p)], capture_output=True, text=True,
                           errors="replace")
        lines = r.stdout.splitlines()
    out = []
    for i, ln in enumerate(lines, 1):
        for h in literal_hits(ex, rel, i, ln, numbers=False):
            h.where = f"{rel}:strings#{i}"
            h.text = f"(compiled) {h.text[:120]}"
            out.append(h)
    return out


def scan(root: Path, ex: Exam, allow: list[dict], view: str, base: Path | None = None) -> dict:
    hits: list[Hit] = loader_hits(root, allow, base)
    nfiles = 0
    for p in files(root):
        rel = str(p.relative_to(root))
        nfiles += 1
        if p.suffix in BIN_EXT or p.suffix == ".safetensors":
            hits += binary_ids(p, ex, rel)
            continue
        if p.stat().st_size > 50_000_000:
            hits.append(Hit("info", "skipped (too large)", rel, ""))
            continue
        raw = p.read_bytes()
        if b"\x00" in raw[:8192] and p.suffix not in TEXT_EXT:
            hits += binary_ids(p, ex, rel)
            continue
        text = raw.decode("utf-8", errors="replace")
        code = p.suffix in CODE_EXT or p.name == "build.rs"
        test = is_test(rel)
        sha = hashlib.sha256(raw).hexdigest()
        prev = ""
        fh: list[Hit] = []
        for i, line in enumerate(text.splitlines(), 1):
            fh += literal_hits(ex, rel, i, line, numbers=True)
            if code:
                fh += code_hits(rel, i, line, prev, view, test)
            prev = (prev + "\n" + line)[-600:]
        for h in fh:
            if h.cat in ("a", "b", "c"):
                a, stale = allowed(allow, sha, h.kind, h.text)
                if a:
                    h.allow, h.cat = a, "allowed"
                elif stale:
                    h.kind = f"{h.kind} [allow-list entry {stale} stale: file changed]"
        hits += fh
    return {"files": nfiles, "hits": hits}


# ------------------------------------------------------------------------------------------------ the loader
LOADER = re.compile(r"library/r(\d+)\.py")


def loaders(root: Path) -> dict[int, Path]:
    return {int(m.group(1)): p for p in sorted((root / "library").glob("r*.py"))
            if (m := LOADER.fullmatch(str(p.relative_to(root))))}


def _changed(a: Path, b: Path, allow: list[dict]) -> tuple[int, int]:
    """(lines that differ, of which outside the allowlist) between loader files a (before) and b (after)."""
    import difflib  # noqa: PLC0415
    la, lb = a.read_text(errors="replace").splitlines(), b.read_text(errors="replace").splitlines()
    diff = [x for x in difflib.unified_diff(la, lb, lineterm="", n=0)
            if x[:1] in "+-" and not x.startswith(("+++", "---"))]
    outside = [x for x in diff if x[1:].strip() and not any(e.get("match") and e["_rx"].search(x[1:].strip())
                                                           for e in allow)]
    return len(diff), len(outside)


def loader_hits(root: Path, allow: list[dict], base: Path | None = None) -> list[Hit]:
    """A night ships its loader as library/r<N+1>.py, byte-identical to r<N>.py unless it changed the loader. Every
    loader that is not byte-identical to the one before it (the package's r<N-1>.py; with a base package, also the
    same file there and the base's newest loader for a new one) is listed as "loader changed" (judged, c)."""
    out: list[Hit] = []
    mine = loaders(root)
    ks = sorted(mine)
    pairs = [(mine[a], mine[b], f"r{b}.py vs r{a}.py") for a, b in zip(ks, ks[1:])]
    if base is not None and (theirs := loaders(base)):
        newest = theirs[max(theirs)]
        for k, p in mine.items():
            ref = theirs.get(k) or (newest if k > max(theirs) else None)
            if ref is not None:
                pairs.append((ref, p, f"r{k}.py vs the input library's {ref.name}"))
    for a, b, what in pairs:
        if a.read_bytes() == b.read_bytes():
            continue
        n, m = _changed(a, b, allow)
        out.append(Hit("c", f"loader changed: {what}: {n} lines differ, {m} match no allow-list line",
                       f"library/{b.name}:1", "(diff)"))
    return out


# ------------------------------------------------------------------------------------------------ report
def verdict(hits: list[Hit]) -> tuple[int, str]:
    cats = {h.cat for h in hits}
    if cats & {"a", "b"}:
        return 3, "HIT (a/b): first-time scores of this library are void for the generation (D108 rule 1)"
    if "c" in cats:
        return 4, "JUDGE (c): behaviour keyed on a task id or a known eval seed, to be judged"
    return 0, "clean"


def table(src: str, ex: Exam, view: str, res: dict, show_allowed: bool) -> str:
    hits = res["hits"]
    code, why = verdict(hits)
    groups: dict[tuple[str, str], list[Hit]] = defaultdict(list)
    for h in hits:
        if h.cat == "info" or (h.cat == "allowed" and not show_allowed):
            continue
        groups[(h.cat, h.kind)].append(h)
    lines = [f"libscan {src}  lineage {ex.n}  view {view}  files {res['files']}  -> exit {code}: {why}",
             f"{'cat':7} {'n':>4}  {'what':96} first at"]
    order = {"a": 0, "b": 1, "c": 2, "allowed": 3}
    for (cat, kind), hs in sorted(groups.items(), key=lambda kv: (order.get(kv[0][0], 9), kv[0][1])):
        extra = f" [{hs[0].allow}]" if cat == "allowed" else ""
        lines.append(f"{cat:7} {len(hs):>4}  {kind[:96]:96} {hs[0].where}{extra}")
    na = sum(1 for h in hits if h.cat == "allowed")
    known = sorted({h.kind.split()[-1] for h in hits if h.cat == "info" and h.kind.startswith("known id")})
    lines.append(f"allowlisted lines: {na}; known ids present: {', '.join(known) or 'none'}")
    return "\n".join(lines)


def from_git(sha: str, libgit: Path) -> Path:
    base = Path(os.environ.get("LIBSCAN_TMP", "/data/jane-hegemon/scratch"))
    base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="libscan-", dir=str(base)))
    a = subprocess.run(["timeout", "120", "git", f"--git-dir={libgit}", "archive", sha], capture_output=True)
    if a.returncode:
        shutil.rmtree(tmp, ignore_errors=True)
        raise SystemExit(f"libscan: git archive {sha}: {a.stderr.decode()[-200:]}")
    subprocess.run(["timeout", "120", "tar", "-x", "-C", str(tmp)], input=a.stdout, check=True)
    return tmp


def run_libraries(run: Path) -> list[tuple[str, Path, Path | None]]:
    """A lineage run's libraries, read-only: the seed library, then every night library that shipped
    (rounds/*/night/night.json `shipped` -> `library_out`, its input `library_in` as the loader base), in round
    order."""
    out: list[tuple[str, Path, Path | None]] = []
    if (run / "seed-library").is_dir():
        out.append(("seed", run / "seed-library", None))
    for nj in sorted(run.glob("rounds/*/night/night.json")):
        try:
            d = json.loads(nj.read_text())
        except (OSError, ValueError):
            continue
        if d.get("shipped") and d.get("library_out") and Path(d["library_out"]).is_dir():
            base = Path(str(d.get("library_in") or ""))
            out.append((f"{nj.parent.parent.name} ({d.get('library_sha_out') or '?'})", Path(d["library_out"]),
                        base if d.get("library_in") and base.is_dir() else None))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--library", help="library package dir, or git:<sha> (with --libgit)")
    ap.add_argument("--run", help="a lineage run dir: scan its seed library and every shipped night library")
    ap.add_argument("--exam", required=True)
    ap.add_argument("--lineage", type=int)
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--view", choices=("wide", "narrow"), help="default: the exam's library_view (absent = wide)")
    ap.add_argument("--allow", default=str(ALLOW))
    ap.add_argument("--libgit", default="/data/jane-hegemon/library.git")
    ap.add_argument("--base", help="the library this one was made from (a night's input): loaders compared with it")
    ap.add_argument("--show-allowed", action="store_true")
    a = ap.parse_args(argv)
    exam_path = Path(a.exam)
    if not exam_path.is_file():
        print(f"libscan: no exam {exam_path}", file=sys.stderr)
        return 2
    view = a.view or ("narrow" if json.loads(exam_path.read_text()).get("library_view") == "narrow" else "wide")
    ex = load_exam(exam_path, a.lineage)
    if a.run:
        libs = run_libraries(Path(a.run))
        if not libs:
            print(f"libscan: no library in {a.run}", file=sys.stderr)
            return 2
        allow = load_allow(Path(a.allow) if a.allow else None, view)
        worst, rows = 0, []
        for label, lib, base in libs:
            res = scan(lib, ex, allow, view, base)
            code, _why = verdict(res["hits"])
            worst = 3 if 3 in (worst, code) else max(worst, code)
            print(table(f"{label} {lib}", ex, view, res, a.show_allowed))
            rows.append({"label": label, "library": str(lib), "exit": code, "files": res["files"],
                         "hits": [h.__dict__ for h in res["hits"] if h.cat != "info"]})
        if a.json_out:
            Path(a.json_out).write_text(json.dumps({"run": a.run, "exam": str(exam_path), "lineage": ex.n,
                                                    "view": view, "exit": worst, "libraries": rows}, indent=1))
        return worst
    if not a.library:
        print("libscan: --library or --run", file=sys.stderr)
        return 2
    tmp = None
    root = Path(a.library)
    if a.library.startswith("git:"):
        tmp = root = from_git(a.library[4:], Path(a.libgit))
    elif not root.is_dir():
        print(f"libscan: no library dir {root}", file=sys.stderr)
        return 2
    try:
        res = scan(root, ex, load_allow(Path(a.allow) if a.allow else None, view), view,
                   Path(a.base) if a.base else None)
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
    code, why = verdict(res["hits"])
    print(table(a.library, ex, view, res, a.show_allowed))
    if a.json_out:
        Path(a.json_out).write_text(json.dumps({
            "library": a.library, "exam": str(exam_path), "lineage": ex.n, "view": view, "exit": code, "verdict": why,
            "files": res["files"],
            "hits": [h.__dict__ for h in res["hits"] if h.cat != "info"],
            "known_ids": sorted({h.kind.split()[-1] for h in res["hits"] if h.kind.startswith("known id")})}, indent=1))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
