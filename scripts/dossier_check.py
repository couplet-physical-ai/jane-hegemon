#!/usr/bin/env python3
"""First-time leak check (D133): fail when a first-time task's situation reaches the drafter.

Why: on Nov 25 Hegemon's own lab diagnosis (lineages/diagnosis.md) described two first-time DEV tasks' stop situations
in plain words; the pack copied it into the drafter's dossier, the drafter wrote it into a candidate's night text, and
Jane's nights put the words into its libraries. Lineage 11 generation 1's result was voided. The rule since then: the
drafter sees first-time content as AGGREGATES only (scores per family / part), never a per-task failure text, scene,
object or stop sentence. This check enforces it on (a) the dossier before the drafter call, (b) every drafted
candidate (its files, label and rationale: the pack's lint), (c) lineages/diagnosis.md, and on any file or dir here.

Distinctive terms of an exam (built in memory, never written, never printed for a sealed task):
  - first-time text: every first-time DEV task's package (task.json strings and keys, its routine.py strings) and the
    strings of the kit modules its routine imports when no known (graduated) task of the exam imports that module;
    the SEALED first-time tasks the same way, read from git history inside this process (the exam's pre-freeze
    version names them; the freeze commit's parent holds their packages). No Vault access, no exam change.
  - terms: word n-grams after lower-casing, stop words dropped and light stemming, built per clause (punctuation
    breaks a clause): 3-grams (contiguous), 2-grams (the next word or the one after it, so "label face down" also
    yields "label down"), and 1-grams.
  - ALLOWED (not distinctive): a term in the lineage's TRAIN shift logs (the text files of every round's
    night/workspace/shiftlogs: what Jane's nights are given), in the seed harness text (RUN/seed, RUN/seed-harness) or
    in its start library's source and notes (RUN/seed-library). A known task's
    definition alone does not allow a term (Jane never reads task definitions). A 1-gram counts only if it is also
    absent from the known tasks' text and the repo's docs (ordinary words of this project) and has >= 6 letters.
  - the train-log term set is cached per train set (RUN/.../trainset.json content sha) under --cache, and per round
    (v3: which set each round had, so a round whose files were pruned is still found): train text is not secret; a
    new round's train set is added on the next check (refresh = automatic, keyed by content).

A hit names its location; for a first-time DEV task it also names the task as F<k> (k = its place among the exam's
sorted dev tasks) and the term; for a SEALED task only the location (no term, no excerpt, no task).

    python3 scripts/dossier_check.py --exam pack/exams/lineage-11.json [--run RUN] [--cache DIR] [--json] PATH...
    python3 scripts/dossier_check.py --exam ... --stats          # counts only
    python3 scripts/dossier_check.py --exam ... --stdin-json     # {"texts": {name: text}} -> {"hits": [...]} (the pack)
    python3 scripts/dossier_check.py --exam ... --run RUN --cache RUN/dossier-check --min-train-sets N --stats PATH...
                                                                 # pre-write gate: exit 1 below N train sets
    python3 scripts/dossier_check.py --exam ... --run RUN --cache DIR --check-sources
                                                                 # can every round's train set be found? counts as
                                                                 # JSON, exit 0 / 1 + the restore command (no terms read,
                                                                 # nothing written: the pack's ftLeakReady)

The allow-set's sources are never silently empty: a round that had a night (night/night.json) and whose train logs are
not on disk, not restored (--trainlogs) and not cached for that round is an error (exit 1), so is a missing run dir
(give --run, or --no-run to check without any allow-set) and a run with nights but no seed. Legitimately empty: no
round has had a night yet (stats train_sets_expected 0), or night.json says the night's workspace had 0 files.

Exit 0 clean, 3 a hit, 1 an error.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
TID_RE = re.compile(r"^T\d{3,4}$")   # tasks/tid.py TID_RE
CACHE_VERSION = 3

STOP = set("""a an the its it it's of to in on at is are be been being and or nor from with by for that this these those
as was were has have had do does did his her their them they which who whom what when where why how s t not no but if
then than so up into onto out off over under about there here can may might will would should could must shall one two
own very just also only each any some all both either neither such more most other same per via you your we our
us me my he she him let""".split())
CLAUSE_RE = re.compile(r"[.,;:!?|()\[\]{}\"<>=/\\]+")
WORD_RE = re.compile(r"[a-z0-9]+")
BLOCK_START = re.compile(r"^\s*([-*+>#|]|\d+[.)])")
SCEN_RE = re.compile(r"\b(T\d{3,4})(?:/[\w:.+-]+){0,2}")
TEXT_SUFFIXES = {".md", ".txt", ".json", ".jsonl", ".log", ".py", ".ts", ".toml", ".yaml", ".yml", ".rs", ".sh", ".csv", ""}


class CheckError(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------------ terms
def stem(w: str) -> str:
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 5 and w.endswith("ing"):
        return w[:-3]
    if len(w) > 4 and w.endswith("ed"):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def clauses(text: str) -> list[list[tuple[str, int, int]]]:
    """-> clauses of the text: [(stemmed word, 1-based line, token position)], stop words dropped (they still count
    in the positions). A line that starts a list item, heading, quote or table row starts a new clause; a wrapped
    line continues the clause; punctuation ends one."""
    out: list[list[tuple[str, int, int]]] = [[]]
    pos = 0
    for n, line in enumerate(text.lower().replace("_", " ").replace("\u2019", "'").split("\n"), 1):
        if BLOCK_START.match(line) or not line.strip():
            out.append([])
        parts = CLAUSE_RE.split(line)
        for k, part in enumerate(parts):
            if k:
                out.append([])
            for w in WORD_RE.findall(part):
                pos += 1
                if len(w) < 2 or w in STOP or any(ch.isdigit() for ch in w):
                    continue
                out[-1].append((stem(w), n, pos))
    return [c for c in out if c]


def located(text: str):
    """-> (term, line, adjacent) for every term occurrence (the line of its first word): 1-grams, 2-grams of the next
    word or the one after it (adjacent = the two words stand next to each other in the text), contiguous 3-grams."""
    for c in clauses(text):
        for i, (w, ln, p) in enumerate(c):
            yield w, ln, True
            if i + 1 < len(c):
                yield f"{w} {c[i + 1][0]}", ln, c[i + 1][2] == p + 1
            if i + 2 < len(c):
                yield f"{w} {c[i + 2][0]}", ln, False
                yield f"{w} {c[i + 1][0]} {c[i + 2][0]}", ln, True


def terms(text: str) -> set[str]:
    return {t for t, _, _ in located(text)}


def strong_terms(texts: list[str]) -> dict[str, bool]:
    """term -> strong: a 1-gram, a 3-gram, or a 2-gram whose words stand next to each other somewhere in the texts."""
    out: dict[str, bool] = {}
    for t in texts:
        for term, _, adj in located(t):
            out[term] = out.get(term, False) or adj or term.count(" ") != 1
    return out


# ------------------------------------------------------------------------------------------------ task text
SKIP_KEYS = {"scene_sha256", "finishes", "orb", "routine", "gt", "hero", "bench", "id", "sha256", "seed", "seeds", "validation"}


def json_strings(obj, out: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in SKIP_KEYS:
                continue
            out.append(str(k))
            json_strings(v, out)
    elif isinstance(obj, list):
        for v in obj:
            json_strings(v, out)
    elif isinstance(obj, str):
        if not re.fullmatch(r"[0-9a-f]{12,}|#[0-9a-f]{6}|[\w./-]+\.(py|orb|usd|xml|json)", obj):
            out.append(obj)


def _const_text(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):   # an f-string: its constant parts
        return " ".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
    return None


def stop_strings(src: str) -> list[str]:
    """The sentences a routine can emit when it stops or explains itself: the text of every StepResult(False, ...),
    every module/class constant named *SAY*, every caption(...) and every reason=... keyword string."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if fn == "StepResult" and len(node.args) >= 2 and isinstance(node.args[0], ast.Constant) \
                    and node.args[0].value is False:
                t = _const_text(node.args[1])
                if t:
                    out.append(t)
            elif fn == "caption" and node.args:
                t = _const_text(node.args[0])
                if t:
                    out.append(t)
            for kw in node.keywords:
                if kw.arg == "reason":
                    t = _const_text(kw.value)
                    if t:
                        out.append(t)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and "SAY" in t.id for t in targets) and node.value is not None:
                t = _const_text(node.value)
                if t:
                    out.append(t)
    return out


def kit_imports(src: str) -> set[str]:
    return set(re.findall(r"(?:from|import)\s+tasks\.kit\.(\w+)", src))


SITUATION_FIELDS = ("title", "setting", "lighting", "objects", "goal", "challenges", "conditions", "work_order",
                    "station_label", "station_objects")


def situation_strings(task_json: str) -> list[str]:
    """A task definition's situation text: title, setting, lighting, objects, goal, challenges, condition (variant)
    names, work order, station label and objects, and the object names of its layout and routine target. Not the
    lab's bookkeeping fields (validation runs, provenance, calibration notes)."""
    try:
        d = json.loads(task_json)
    except ValueError:
        return [task_json]
    if not isinstance(d, dict):
        return []
    out: list[str] = []
    for k in SITUATION_FIELDS:
        json_strings(d.get(k), out)
    items = (d.get("layout") or {}).get("items") if isinstance(d.get("layout"), dict) else None
    if isinstance(items, dict):
        out.extend(str(k) for k in items)
    tgt = (d.get("routine_cfg") or {}).get("target") if isinstance(d.get("routine_cfg"), dict) else None
    if isinstance(tgt, dict) and isinstance(tgt.get("name"), str):
        out.append(tgt["name"])
    return out


def task_text(task_json: str, routine: str) -> list[str]:
    return situation_strings(task_json) + stop_strings(routine)


def git(args: list[str], repo: Path = REPO) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def sealed_ids_of(exam_rel: str, dev: set[str], repo: Path = REPO) -> tuple[str, list[str]]:
    """-> (commit, sealed task ids): the pre-freeze exam is the newest version of the exam with first_time.tasks and no
    first_time.dev; its tasks less the dev tasks the freeze wrote (the next version's dev, and today's) were sealed.
    ("", []) when the history has none. In memory only."""
    log = git(["log", "--format=%H", "--", exam_rel], repo)
    newer_dev: set[str] = set()
    for h in (log or "").split():
        raw = git(["show", f"{h}:{exam_rel}"], repo)
        if not raw:
            continue
        try:
            ft = json.loads(raw).get("first_time") or {}
        except ValueError:
            continue
        tasks = set((ft.get("tasks") or {}).keys())
        if tasks and not ft.get("dev"):
            return h, sorted(t for t in tasks - newer_dev - dev if TID_RE.match(t))
        newer_dev = set(ft.get("dev") or []) or newer_dev
    return "", []


def sealed_packages(exam_rel: str, dev: set[str], repo: Path = REPO) -> list[tuple[str, str]]:
    """The sealed first-time tasks' (task.json, routine.py) from git history, in memory: the newest version of the exam
    whose first_time.tasks holds tasks that are not dev (the pre-freeze exam) names them; the packages are read at
    that commit. -> [(task_json, routine_src)]. Never returns or prints a task id."""
    h, sealed = sealed_ids_of(exam_rel, dev, repo)
    pkgs = []
    for t in sealed:
        tj = git(["show", f"{h}:tasks/{t}/task.json"], repo)
        if tj is None:
            continue
        pkgs.append((tj, git(["show", f"{h}:tasks/{t}/routine.py"], repo) or ""))
    return pkgs


def file_text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# ------------------------------------------------------------------------------------------------ allowed terms
SHIFTLOGS = Path("night") / "workspace" / "shiftlogs"
TRAINSET = Path("night") / "train" / "trainset.json"
RESTORE_HINT = ("restore them read-only from the stamped archive into a scratch dir and pass it as --trainlogs DIR, e.g. "
                "AWS_PROFILE=exowatt-sso timeout 14400 aws s3 sync s3://exowatt-jane-hegemon-archive/runs/<lineage>/rounds/ "
                "DIR/rounds/ --exclude '*' --include '*/night/workspace/shiftlogs/*' --include '*/night/train/trainset.json' "
                "--exclude '*.jpg' --exclude '*.npz'")


def train_rounds(run: Path | None) -> list[Path]:
    """The rounds that HAVE a train set: a night ran (rounds/<r>/night/night.json, a top-level night file every prune
    keeps) or its shift logs are on disk (a night under way). A round without either never had a night: it is not
    expected, and a lineage before its first night legitimately has none."""
    if run is None:
        return []
    return sorted({p.parents[1] for p in run.glob("rounds/*/night/night.json")}
                  | {p.parents[2] for p in run.glob("rounds/*/night/workspace/shiftlogs")})


def _night_files(rnd: Path) -> int | None:
    """night.json's workspace file count (0 = the night was given an empty workspace: a legitimately empty set)."""
    try:
        w = json.loads((rnd / "night" / "night.json").read_text()).get("workspace")
        return int(w["files"]) if isinstance(w, dict) and "files" in w else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def _listing(ws: Path) -> list[str]:
    return sorted(str(p.relative_to(ws)) + f":{p.stat().st_size}" for p in ws.rglob("*")
                  if p.is_file() and p.suffix in TEXT_SUFFIXES)


def load_cache(cf: Path | None) -> tuple[dict[str, list[str]], dict[str, dict]]:
    """-> (sets {content key: terms}, rounds {round name: {key, files}}). A v2 file (sets only, no round names) is read
    from the same dir: its sets can serve a round only once a v3 file names the round."""
    sets: dict[str, list[str]] = {}
    rounds: dict[str, dict] = {}
    if cf is None:
        return sets, rounds
    v2 = cf.with_name(cf.name.replace(f"-v{CACHE_VERSION}-", "-v2-"))
    for f in (v2, cf):
        if not f.exists():
            continue
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError) as e:
            raise CheckError(f"train-term cache {f}: unreadable ({e})") from e
        if f is cf:
            sets.update(d.get("sets") or {})
            rounds.update(d.get("rounds") or {})
        else:
            sets.update(d)
    return sets, rounds


def train_terms(run: Path | None, cache: Path | None, trainlogs: Path | None = None,
                resolve_only: bool = False) -> tuple[set[str], dict]:
    """Every term of the lineage's train shift logs (text files under rounds/<r>/night/workspace/shiftlogs: the Veil's
    logs a night is given), for every round that has a train set (train_rounds). Each round's set is found, in order:
      1. live: its shiftlogs on disk (the cache keeps it by content: sha of trainset.json and the file listing);
      2. restored: TRAINLOGS/rounds/<r>/night/workspace/shiftlogs (+ train/trainset.json), an archive restore;
      3. cached: the cache names the round (v3 `rounds`) and holds its set (the prune removed the files after a check
         read them; lineage 11's were attributed from the archive's trainset.json and the removal manifest).
    A round found nowhere is an ERROR (CheckError), never an empty set: an empty allow-set makes every term of a
    first-time task look unseen (the check over-fires: a frozen required candidate would be withdrawn). Legitimately
    empty: no round has a night yet (train_sets_expected 0), or a night's night.json says workspace files 0.
    A cached round whose live dir now holds FEWER files than when it was cached (a partial prune) is served from the
    cache. -> (terms, stats with train_sets = rounds found, by source).
    resolve_only (--check-sources): the same resolution and the same errors, but no term is read and nothing is written
    (terms = the empty set: only the stats count)."""
    stats = {"train_sets": 0, "train_sets_expected": 0, "train_sets_live": 0, "train_sets_restored": 0,
             "train_sets_cached": 0, "train_sets_empty": 0, "train_files": 0}
    if run is None:
        return set(), stats
    if not run.is_dir():
        raise CheckError(f"run dir {run}: not a directory (the allow-set's source is missing)")
    rid = hashlib.sha256(str(run.resolve()).encode()).hexdigest()[:12]   # one cache file per run dir
    cf = cache / f"train-terms-v{CACHE_VERSION}-{rid}.json" if cache else None
    sets, rounds = load_cache(cf)
    out: set[str] = set()
    seen_files: set[str] = set()
    changed = False
    missing: list[str] = []
    expected = train_rounds(run)
    stats["train_sets_expected"] = len(expected)

    def read_set(ws: Path, ts: Path, listing: list[str]) -> str:
        nonlocal changed
        key = hashlib.sha256((ts.read_bytes() if ts.exists() else b"") + "\n".join(listing).encode()).hexdigest()[:24]
        if key not in sets:
            got: set[str] = set()
            for p in sorted(ws.rglob("*")):
                if not p.is_file() or p.suffix not in TEXT_SUFFIXES:
                    continue
                b = p.read_bytes()
                h = hashlib.sha256(b).hexdigest()
                if h in seen_files:
                    continue
                seen_files.add(h)
                got |= terms(b.decode("utf-8", errors="replace"))
            sets[key] = sorted(got)
            changed = True
        return key

    for rnd in expected:
        name = rnd.name
        cached = rounds.get(name) if isinstance(rounds.get(name), dict) and rounds[name].get("key") in sets else None
        src = None
        for base, kind in ((run, "live"), (trainlogs, "restored")):
            ws = base / "rounds" / name / SHIFTLOGS if base else None
            if ws is None or not ws.is_dir():
                continue
            listing = _listing(ws)
            if not listing or (cached and len(listing) < int(cached.get("files", 0))):
                continue   # an emptied or partly pruned dir is not the round's set
            if resolve_only:
                src = (kind, None, len(listing))
                break
            key = read_set(ws, base / "rounds" / name / TRAINSET, listing)
            if rounds.get(name) != {"key": key, "files": len(listing)}:
                rounds[name] = {"key": key, "files": len(listing)}
                changed = True
            src = (kind, key, len(listing))
            break
        if src is None and cached:
            src = ("cached", cached["key"], int(cached.get("files", 0)))
        if src is None and _night_files(rnd) == 0:
            stats["train_sets_empty"] += 1
            stats["train_sets"] += 1
            continue
        if src is None:
            missing.append(name)
            continue
        if not resolve_only:
            out.update(sets[src[1]])
        stats[f"train_sets_{src[0]}"] += 1
        stats["train_sets"] += 1
        stats["train_files"] += src[2]
    if cf and changed and not resolve_only:
        try:
            cf.parent.mkdir(parents=True, exist_ok=True)
            tmp = cf.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": CACHE_VERSION, "run": str(run.resolve()), "sets": sets, "rounds": rounds}))
            tmp.replace(cf)
        except OSError:
            pass   # a cache that cannot be written only costs time
    if missing:
        raise CheckError(f"{len(missing)} of {len(expected)} round(s) of {run} had a night but their train shift logs are "
                         f"gone (pruned?) and are neither cached under --cache nor restored under --trainlogs "
                         f"(first: {missing[0]}): the allow-set would be incomplete; {RESTORE_HINT}")
    if not resolve_only:
        stats["train_terms"] = len(out)
    return out, stats


LIB_SUFFIXES = {".rs", ".py", ".md", ".toml", ".txt"}


def seed_sources(run: Path | None) -> int:
    return sum((run / d).is_dir() for d in ("seed", "seed-harness", "seed-library")) if run is not None else 0


def need_seed(run: Path | None, tstats: dict) -> None:
    if tstats["train_sets_expected"] and not seed_sources(run):
        raise CheckError(f"run dir {run}: has nights but no seed, seed-harness or seed-library (the allow-set's seed "
                         "source is missing)")


def check_sources(run: Path, cache: Path | None, trainlogs: Path | None = None) -> dict:
    """--check-sources (the pack's ftLeakReady asks this before it turns the check on): can every round that had a night
    have its train set found (live, restored, cached), and is there a seed? No term is read, nothing is written. ->
    the counts (train_sets_expected 0: no round has had a night yet, nothing to check against). Raises CheckError with
    the restore command otherwise, exactly as the check itself would."""
    _, tstats = train_terms(run, cache, trainlogs, resolve_only=True)
    need_seed(run, tstats)
    return {**tstats, "seed_sources": seed_sources(run)}


def seed_terms(run: Path | None) -> set[str]:
    """Words already in Jane's reach before any draft: the seed harness (RUN/seed, RUN/seed-harness) and the source
    and notes of its start library (RUN/seed-library: .rs .py .md .toml .txt, no build folder)."""
    out: set[str] = set()
    if run is None:
        return out
    for d in (run / "seed", run / "seed-harness"):
        if d.is_dir():
            for p in sorted(d.rglob("*")):
                if p.is_file() and p.suffix in TEXT_SUFFIXES:
                    out |= terms(file_text(p))
    lib = run / "seed-library"
    if lib.is_dir():
        for p in sorted(lib.rglob("*")):
            if p.is_file() and p.suffix in LIB_SUFFIXES and not {"target", ".git", "__pycache__"} & set(p.relative_to(lib).parts):
                out |= terms(file_text(p))
    return out


def ordinary_words(known_texts: list[str], repo: Path = REPO) -> set[str]:
    """1-grams of the known tasks' text and the repo's docs (ordinary words of this project)."""
    out: set[str] = set()
    for t in known_texts:
        out |= {g for g in terms(t) if " " not in g}
    docs = repo / "docs"
    if docs.is_dir():
        for p in sorted(docs.rglob("*.md")):
            out |= {g for g in terms(file_text(p)) if " " not in g}
    return out


# ------------------------------------------------------------------------------------------------ the term set
class TermSet:
    """Per first-time task: its distinctive terms -> strong (see strong_terms). A STRONG occurrence fires alone: a
    3-gram, a rare 1-gram, or a strong 2-gram whose words stand next to each other in the checked text too. A weak
    occurrence (a 2-gram across a skipped word or a stop word) fires only with another distinct term of the same task
    within one line of it. Sealed tasks are held in memory under an index and never named."""

    def __init__(self, dev: dict[str, dict[str, bool]], sealed: list[dict[str, bool]], stats: dict,
                 dev_ids: dict[str, str] | None = None, sealed_ids: set[str] | None = None):
        self.dev = dev
        self.sealed = sealed
        self.stats = stats
        self.dev_ids = dev_ids or {}          # task id -> "F<k>" (never printed)
        self.sealed_ids = sealed_ids or set()  # in memory only

    def hits(self, name: str, text: str) -> list[dict]:
        lines = text.split("\n")
        out: list[dict] = []
        # a first-time task's own id names it; a scenario id of a KNOWN task (<id>/<condition>/<profile>, the dev
        # tables) is the lab's reference, not a situation: blanked before the words are read
        for n, line in enumerate(lines, 1):
            for m in SCEN_RE.finditer(line):
                tid = m.group(1)
                if tid in self.dev_ids:
                    out.append({"path": name, "line": n, "kind": "first-time-dev", "task": self.dev_ids[tid],
                                "terms": ["<its task id>"], "excerpt": re.sub(r"T\d{3,4}", "<t>", line.strip()[:240])})
                elif tid in self.sealed_ids:
                    out.append({"path": name, "line": n, "kind": "sealed"})
        text = SCEN_RE.sub(lambda m: " " * len(m.group(0)), text)
        occ = list(located(text))
        tasks = [(f, ts, False) for f, ts in self.dev.items()] + [(f"S{i}", ts, True) for i, ts in enumerate(self.sealed)]
        for f, ts, sealed in tasks:
            mine = [(t, ln, adj) for t, ln, adj in occ if t in ts]
            if not mine:
                continue
            by_line: dict[int, set[str]] = {}
            for t, ln, _ in mine:
                by_line.setdefault(ln, set()).add(t)
            fired: dict[int, set[str]] = {}
            for t, ln, adj in mine:
                n = t.count(" ")
                strong = n == 0 or n == 2 or (ts[t] and adj)
                near = set().union(*(by_line.get(x, set()) for x in (ln - 1, ln, ln + 1)))
                if strong or len(near) >= 2:
                    fired.setdefault(ln, set()).add(t)
            for ln in sorted(fired):
                if sealed:
                    out.append({"path": name, "line": ln, "kind": "sealed"})
                else:
                    out.append({"path": name, "line": ln, "kind": "first-time-dev", "task": f, "terms": sorted(fired[ln]),
                                "excerpt": re.sub(r"T\d{3,4}", "<t>", lines[ln - 1].strip()[:240]) if ln - 1 < len(lines) else ""})
        # one sealed hit per line, whichever sealed task it is
        seen: set[int] = set()
        keep = []
        for h in out:
            if h["kind"] == "sealed":
                if h["line"] in seen:
                    continue
                seen.add(h["line"])
            keep.append(h)
        return sorted(keep, key=lambda h: (h["line"], h["kind"], h.get("task", "")))


def build(exam_path: Path, run: Path | None = None, cache: Path | None = None, repo: Path = REPO,
          sealed_extra: list[str] | None = None, trainlogs: Path | None = None) -> TermSet:
    """The exam's distinctive first-time terms. `sealed_extra`: more sealed-side text (tests build a planted case in
    memory with it). A PRE-FREEZE exam (first_time.tasks, no first_time.dev: e.g. a simulated next-lineage exam) has
    every first-time task checked like a sealed one (a hit is a location only: some will be sealed at the draw)."""
    try:
        exam = json.loads(exam_path.read_text())
    except (OSError, ValueError) as e:
        raise CheckError(f"exam {exam_path}: {e}") from e
    ft = exam.get("first_time") or {}
    dev = sorted(t for t in (ft.get("dev") or []) if isinstance(t, str))
    grad = sorted((exam.get("graduated") or {}).get("tasks") or {})
    tasks_dir = Path(os.environ.get("JH_TASKS_DIR", str(repo / "tasks")))
    kit = tasks_dir / "kit"
    known_texts: list[str] = []
    known_mods: set[str] = set()
    for t in grad:
        d = tasks_dir / t
        rt = file_text(d / "routine.py")
        known_mods |= kit_imports(rt)
        known_texts.extend(task_text(file_text(d / "task.json"), rt))

    def package_text(tj: str, rt: str) -> list[str]:
        txt = task_text(tj, rt)
        for m in sorted(kit_imports(rt) - known_mods):   # a kit module no known task uses: its stop sentences
            txt.extend(stop_strings(file_text(kit / f"{m}.py")))
        return txt

    dev_texts: dict[str, list[str]] = {}
    missing = 0
    for k, t in enumerate(dev, 1):
        d = tasks_dir / t
        if not (d / "task.json").exists():
            missing += 1
            continue
        dev_texts[f"F{k}"] = package_text(file_text(d / "task.json"), file_text(d / "routine.py"))
    sealed_texts: list[list[str]] = []
    try:
        rel = str(exam_path.resolve().relative_to(repo.resolve()))
    except ValueError:   # an exam outside this checkout: its namesake under pack/exams/ gives the history
        rel = f"pack/exams/{exam_path.name}" if (repo / "pack" / "exams" / exam_path.name).exists() else None
    if rel:
        sealed_texts = [package_text(tj, rt) for tj, rt in sealed_packages(rel, set(dev), repo)]
    n_sealed = len(sealed_texts)
    prefreeze: list[str] = []
    if not dev and isinstance(ft.get("tasks"), dict):
        prefreeze = sorted(t for t in ft["tasks"] if isinstance(t, str) and TID_RE.match(t))
        for t in prefreeze:
            d = tasks_dir / t
            if not (d / "task.json").exists():
                missing += 1
                continue
            sealed_texts.append(package_text(file_text(d / "task.json"), file_text(d / "routine.py")))
    n_prefreeze = len(sealed_texts) - n_sealed
    if sealed_extra:
        sealed_texts.append(list(sealed_extra))
    allowed, tstats = train_terms(run, cache, trainlogs)
    need_seed(run, tstats)
    allowed |= seed_terms(run)
    ordinary = ordinary_words(known_texts, repo)

    def distinctive(texts: list[str]) -> dict[str, bool]:
        return {g: st for g, st in strong_terms(texts).items()
                if g not in allowed and (" " in g or (len(g) >= 6 and g not in ordinary))}

    dev_terms = {f: distinctive(t) for f, t in dev_texts.items()}
    sealed_terms = [distinctive(t) for t in sealed_texts]
    dv = set().union(*dev_terms.values()) if dev_terms else set()
    sv = set().union(*sealed_terms) if sealed_terms else set()
    want = (ft.get("split_draw") or {}).get("heldout") if isinstance(ft.get("split_draw"), dict) else None
    if isinstance(want, int) and n_sealed < want:
        print(f"dossier_check: WARNING the sealed side is incomplete: {n_sealed} of {want} sealed tasks read from the exam's "
              "git history (a shallow clone, or the exam outside this checkout): sealed text is checked only for those",
              file=sys.stderr)
    if missing:
        print(f"dossier_check: WARNING {missing} first-time dev task package(s) missing under {tasks_dir}", file=sys.stderr)
    stats = {"dev_tasks": len(dev_texts), "dev_missing": missing, "sealed_tasks": n_sealed, "sealed_expected": want,
             "prefreeze_tasks": n_prefreeze, "seed_sources": seed_sources(run),
             "terms_dev": len(dv), "terms_sealed": len(sv),
             "terms_by_n": {str(n): sum(1 for g in dv | sv if g.count(" ") + 1 == n) for n in (1, 2, 3)},
             "strong_2grams": sum(1 for ts in [*dev_terms.values(), *sealed_terms] for g, st in ts.items() if st and g.count(" ") == 1),
             "allowed_terms": len(allowed), **tstats}
    sealed_ids = (set(sealed_ids_of(rel, set(dev), repo)[1]) if rel else set()) | set(prefreeze)
    return TermSet(dev_terms, sealed_terms, stats, {t: f"F{k}" for k, t in enumerate(dev, 1)}, sealed_ids)


# ------------------------------------------------------------------------------------------------ inputs
def candidate_json_text(p: Path) -> str:
    """candidate.json: its label and rationale (the drafter's own words), and every other string."""
    try:
        d = json.loads(p.read_text())
    except (OSError, ValueError):
        return file_text(p)
    out: list[str] = []
    if isinstance(d, dict):
        for k in ("label", "rationale"):
            if isinstance(d.get(k), str):
                out.append(d[k])
        rest = {k: v for k, v in d.items() if k not in ("label", "rationale", "id")}
        json_strings(rest, out)
    return "\n".join(out)


def inputs(paths: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for a in paths:
        p = Path(a)
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and f.suffix in TEXT_SUFFIXES and ".git" not in f.parts:
                    out.append((str(f), candidate_json_text(f) if f.name == "candidate.json" else file_text(f)))
        elif p.is_file():
            out.append((str(p), candidate_json_text(p) if p.name == "candidate.json" else file_text(p)))
        else:
            raise CheckError(f"{a}: no such file or directory")
    return out


def default_run(exam_path: Path) -> Path | None:
    m = re.search(r"lineage-(\d+)\.json$", exam_path.name)
    if not m:
        return None
    d = ROOT / "runs" / f"lineage-{m.group(1)}"
    return d if d.is_dir() else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--exam", required=True, help="the lineage's exam (pack/exams/lineage-N.json)")
    ap.add_argument("--run", help="the lineage's run dir (train shift logs, seed harness); default ROOT/runs/lineage-N")
    ap.add_argument("--no-run", action="store_true", help="no run dir: no train-log or seed allow-set (more hits)")
    ap.add_argument("--cache", help="dir for the cached train-log term sets (train text only)")
    ap.add_argument("--trainlogs", help="a restored copy of the run's pruned train logs (DIR/rounds/<r>/night/workspace/"
                    "shiftlogs and night/train/trainset.json, as restored from the archive)")
    ap.add_argument("--min-train-sets", type=int, default=0,
                    help="exit 1 unless the allow-set holds at least N rounds' train sets (a pre-write gate)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--stats", action="store_true", help="print the term counts (no terms)")
    ap.add_argument("--stdin-json", action="store_true", help='read {"texts": {name: text}}, write {"hits": [...]}')
    ap.add_argument("--check-sources", action="store_true",
                    help="only resolve every round's train set (live, --trainlogs, --cache) and the seed: print the counts "
                    "as JSON, exit 0, or 1 with the restore command; reads no term, writes nothing (the pack's ftLeakReady)")
    ap.add_argument("paths", nargs="*")
    a = ap.parse_args(argv)
    try:
        exam = Path(a.exam)
        run = None if a.no_run else (Path(a.run) if a.run else default_run(exam))
        if run is not None and not run.is_dir():
            raise CheckError(f"--run {run}: not a directory")
        if run is None and not a.no_run:
            raise CheckError(f"no run dir for {exam.name} (the allow-set's source): give --run RUN, or --no-run to check "
                             "without any train-log or seed allow-set (more hits)")
        if a.check_sources:
            if run is None:
                raise CheckError("--check-sources needs a run dir (--run RUN)")
            st = check_sources(run, Path(a.cache) if a.cache else None, Path(a.trainlogs) if a.trainlogs else None)
            if st["train_sets"] < a.min_train_sets:
                raise CheckError(f"the allow-set holds {st['train_sets']} train set(s), fewer than --min-train-sets "
                                 f"{a.min_train_sets}")
            print(json.dumps({"sources": st}))
            return 0
        ts = build(exam, run, Path(a.cache) if a.cache else None,
                   trainlogs=Path(a.trainlogs) if a.trainlogs else None)
        if ts.stats["train_sets"] < a.min_train_sets:
            raise CheckError(f"the allow-set holds {ts.stats['train_sets']} train set(s), fewer than --min-train-sets "
                             f"{a.min_train_sets}: " + json.dumps({k: v for k, v in ts.stats.items() if k.startswith('train_')}))
        if a.stdin_json:
            req = json.loads(sys.stdin.read() or "{}")
            items = [(str(k), str(v)) for k, v in (req.get("texts") or {}).items()]
        else:
            items = inputs(a.paths)
        hits = [h for name, text in items for h in ts.hits(name, text)]
    except (CheckError, OSError, ValueError) as e:
        print(f"dossier_check: error: {e}", file=sys.stderr)
        return 1
    if a.json or a.stdin_json:
        print(json.dumps({"hits": hits, "stats": ts.stats, "checked": len(items)}, indent=None if a.stdin_json else 1))
    else:
        if a.stats or not items:
            print("terms: " + json.dumps(ts.stats))
        for h in hits:
            if h["kind"] == "sealed":
                print(f"{h['path']}:{h['line']}: names a sealed first-time task's situation")
            else:
                terms = ", ".join(f'"{t}"' for t in h["terms"])
                print(f"{h['path']}:{h['line']}: names a first-time task's situation ({h['task']}: {terms}): {h['excerpt']}")
        print(f"{len(items)} text(s) checked, {len(hits)} hit(s)")
    return 3 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
