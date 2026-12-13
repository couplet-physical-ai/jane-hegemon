"""Skips for tests that read material withheld from the public release.

The public jane-hegemon tree leaves out what the private one carries: the frozen exams (pack/exams/*, pack/exam.json,
pack/freeze-manifest*), the Vault digests (vault/digests/**), the held-out task packages, the generated Isaac USD
(tasks/*/isaac/**), the NVIDIA-licensed carton assets (tasks/kit/realism/assets4/cartons, fetched by prep.py) and a
few operations docs. A test that needs one of them skips with a reason that starts with REASON, so ci/suite.py lists
it under "withheld from the public release" (pack/test/withheld.ts is the node twin). On a checkout that has the
material, the test runs as before.

    from ci.withheld import skip_if_withheld, require_withheld

    @skip_if_withheld("pack/exams/lineage-3.json", "the lineage-3 exam")
    class T(unittest.TestCase): ...

    def test_x(self):
        require_withheld(EXAM, "the lineage-11 exam")      # raises unittest.SkipTest when missing

Stdlib only.
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path

REPO = Path(os.path.abspath(__file__)).parents[1]
REASON = "withheld from the public release"


def _paths(paths) -> list[Path]:
    if isinstance(paths, (str, os.PathLike)):
        paths = [paths]
    return [p if p.is_absolute() else REPO / p for p in map(Path, paths)]


def _rel(p: Path) -> str:
    try:
        return str(p.relative_to(REPO))
    except ValueError:
        return str(p)


def missing(paths) -> list[Path]:
    """The given paths (repo-relative or absolute; a glob pattern is missing when it matches nothing) that are absent."""
    out = []
    for p in _paths(paths):
        if any(c in str(p) for c in "*?["):
            rel = _rel(p)
            base = REPO if not Path(rel).is_absolute() else Path("/")
            if not any(base.glob(rel.lstrip("/"))):
                out.append(p)
        elif not p.exists():
            out.append(p)
    return out


def reason(what: str, paths=()) -> str:
    gone = [_rel(p) for p in _paths(paths)] if paths else []
    return f"{REASON}: {what}" + (f" ({', '.join(gone)})" if gone else "")


def withheld(paths, what: str) -> str | None:
    """The skip reason when any of `paths` is missing, else None."""
    gone = missing(paths)
    return reason(what, gone) if gone else None


def read_text(path, default: str | None = None) -> str | None:
    """A module-level read of a withheld file: its text, or `default` when this checkout does not have it (pair it with
    skip_if_withheld on the classes that use it)."""
    p = _paths(path)[0]
    return p.read_text() if p.exists() else default


def skip_if_withheld(paths, what: str):
    """unittest decorator (class or method): skip when any of `paths` is missing from this checkout."""
    why = withheld(paths, what)
    return unittest.skipIf(why is not None, why or "")


def require_withheld(paths, what: str) -> None:
    """Inside a test or setUp: raise unittest.SkipTest when any of `paths` is missing from this checkout."""
    why = withheld(paths, what)
    if why:
        raise unittest.SkipTest(why)


def skip_withheld(what: str):
    """Unconditional decorator for a test whose input is withheld but not a single path (e.g. a held-out task id that
    only the private tree's fixtures carry)."""
    return unittest.skip(reason(what))


# ------------------------------------------------------------------------------------------------ task packages
CARTONS = REPO / "tasks" / "kit" / "realism" / "assets4" / "cartons"   # NVIDIA-licensed; tasks/kit/realism prep fetches


def isaac_reason(task_dir, dressed_only: bool = True) -> str | None:
    """The skip reason when a task package's generated Isaac USD (tasks/<TID>/isaac/, withheld: regenerate with the
    tasks.kit build scripts) is missing and the test needs it, else None. dressed_only: only a package whose compile
    checks a pinned realism layer (dressing_level >= 2) needs it; a level-1 package compiles without its setting."""
    import json  # noqa: PLC0415
    d = Path(task_dir)
    if (d / "isaac").is_dir():
        return None
    if dressed_only:
        try:
            if int(json.loads((d / "task.json").read_text()).get("dressing_level") or 1) < 2:
                return None
        except (OSError, ValueError):
            pass
    return reason(f"generated Isaac USD of {d.name}", [d / "isaac"])


def task_reason(tid: str) -> str | None:
    """The skip reason when tasks/<tid>/ (a held-out task's package) is missing, else None."""
    d = REPO / "tasks" / tid
    return None if (d / "task.json").exists() else reason(f"held-out task package {tid}", [d])


def subtest_skip(case: unittest.TestCase, why: str | None, **params) -> bool:
    """Inside a loop over packages: when `why`, record one skipped subtest for this item and return True (the caller
    `continue`s); the loop's other items are still checked."""
    if not why:
        return False
    with case.subTest(**params):
        case.skipTest(why)
    return True


# ------------------------------------------------------------------------------------------------ the lineage-1 exam
EXAM_L1 = REPO / "pack" / "exam.json"                                  # withheld (lineage 1's frozen exam)
STANDIN_L1 = REPO / "ci" / "fixtures" / "exam-lineage-1.standin.json"   # public stand-in built from stage/exam.py


STANDINS = {1: STANDIN_L1, 2: REPO / "ci" / "fixtures" / "exam-lineage-2.standin.json"}


def exam_file(n: int) -> Path:
    """Lineage n's frozen exam in this checkout (1: pack/exam.json, else pack/exams/lineage-n.json)."""
    return EXAM_L1 if int(n) == 1 else REPO / "pack" / "exams" / f"lineage-{int(n)}.json"


def exam_files(ns) -> list[Path]:
    """Lineage n's exam files for every n in `ns` (a test that walks real exams, e.g. "lineages 1-10 are untouched");
    unittest.SkipTest naming them when this checkout lacks any (never a vacuous pass over fewer files)."""
    ns = list(ns)
    paths = [exam_file(n) for n in ns]
    require_withheld(paths, f"the lineage {ns[0]}-{ns[-1]} exams" if len(ns) > 1 else f"the lineage-{ns[0]} exam")
    return paths


def all_exams() -> list[Path]:
    """Every pack/exams/lineage-*.json (a test that walks all frozen exams); unittest.SkipTest when this checkout has
    none, so the walk never passes vacuously."""
    fs = sorted((REPO / "pack" / "exams").glob("lineage-*.json"))
    if not fs:
        raise unittest.SkipTest(reason("every frozen exam", ["pack/exams/lineage-*.json"]))
    return fs


def lineage1_exam() -> Path:
    """pack/exam.json when this checkout has it, else the public stand-in (same keys; the conditions, profiles and seed
    blocks stage/exam.py documents)."""
    return exam_path(1)


def exam_path(n: int) -> Path:
    """Lineage n's exam when this checkout has it; else the public stand-in for lineages 1 and 2 (the structural keys
    only, from public code); else unittest.SkipTest naming the withheld exam (a test that needs lineage 3+'s real
    exam does not run on the public tree)."""
    p = exam_file(n)
    if p.exists():
        return p
    if int(n) in STANDINS:
        return STANDINS[int(n)]
    raise unittest.SkipTest(reason(f"the lineage-{int(n)} exam", [p]))


def load_exam(n: int) -> dict:
    """The exam as a dict (exam_path's rules: unittest.SkipTest when lineage n's exam is withheld)."""
    import json  # noqa: PLC0415
    return json.loads(exam_path(n).read_text())


class Withheld(dict):
    """Stands in for a module-level constant read from withheld material: any use (a key, iteration, len, bool,
    `{**x}`, a copy) raises unittest.SkipTest with the reason, so only the tests that read it skip."""

    def __init__(self, why: str):
        super().__init__({"withheld": why})   # not empty: json.dumps's C fast path for {} would not call items()
        self.why = why

    def _skip(self, *a, **k):
        raise unittest.SkipTest(self.why)

    __getitem__ = __setitem__ = __delitem__ = __iter__ = __len__ = __contains__ = __bool__ = __or__ = __ror__ = _skip
    __ior__ = __eq__ = __ne__ = _skip
    __hash__ = None
    get = keys = items = values = copy = pop = setdefault = update = __copy__ = __deepcopy__ = __reduce_ex__ = _skip

    def __repr__(self):
        return f"<{self.why}>"


def derive(fn, *bases):
    """fn(*bases), or a Withheld placeholder when one of the bases is withheld (for module-level constants built from
    an exam: `L3_NO_BLOCK = derive(lambda e: {k: v for k, v in e.items() if k != "first_time"}, L3)`)."""
    for b in bases:
        if isinstance(b, Withheld):
            return Withheld(b.why)
    return fn(*bases)


def exam(n: int) -> dict:
    """For a module-level constant: lineage n's exam as a dict when this checkout has it (or a stand-in, lineages 1-2),
    else a Withheld placeholder that skips the test which uses it."""
    try:
        return load_exam(n)
    except unittest.SkipTest as e:
        return Withheld(str(e))


def lineage1_env() -> dict:
    """{} when pack/exam.json is here; else {"JH_EXAM": the stand-in}, for a test whose code falls back to
    pack/exam.json when JH_EXAM is unset (patch it into os.environ for the test)."""
    return {} if EXAM_L1.exists() else {"JH_EXAM": str(STANDIN_L1)}


def preload_round() -> str | None:
    """stage/round.py reads its exam at import (JH_EXAM, else pack/exam.json). Without pack/exam.json, import it once
    against the stand-in so every test module that imports it loads; the environment is left as it was (JH_EXAM is
    not exported to the tests or their subprocesses). -> a note for the suite's report, or None."""
    if EXAM_L1.exists() or os.environ.get("JH_EXAM"):
        return None
    import importlib  # noqa: PLC0415
    import sys  # noqa: PLC0415
    os.environ["JH_EXAM"] = str(STANDIN_L1)
    try:
        sys.modules.pop("stage.round", None)
        importlib.import_module("stage.round")
    finally:
        os.environ.pop("JH_EXAM", None)
    return f"pack/exam.json is {REASON}: stage.round loaded against {_rel(STANDIN_L1)}"


# ------------------------------------------------------------------------------------------------ import failures
# what the public release leaves out, repo-relative (a module-level read of one of these is a withheld skip)
PREFIXES = ("pack/exams/", "pack/exam.json", "pack/freeze-manifest", "vault/digests/", "docs/operations/spend.md",
            "docs/operations/data-archive.md", ".woodpecker/")
_FNF = __import__("re").compile(r"FileNotFoundError: \[Errno 2\] No such file or directory: '([^']+)'")


def import_failure_reason(message: str) -> str | None:
    """A test module that failed to import because a module-level read hit a withheld file (a test file that must
    stay byte-identical, e.g. one a lineage boundary patch carries): the skip reason, else None."""
    m = _FNF.search(message or "")
    if not m:
        return None
    p = Path(m.group(1))
    rel = _rel(p if p.is_absolute() else REPO / p)
    if rel.startswith(PREFIXES) and not (REPO / rel).exists():
        return reason("a file the module reads at import", [rel])
    return None
