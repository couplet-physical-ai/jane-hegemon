#!/usr/bin/env python3
"""Roadrunner CI: every test suite is its own step (.woodpecker/ci.yaml) and reports whether or not another is red.

  python3 ci/suite.py <suite>   run one suite: every test's line, then a summary block
                                (SUITE <name>: ran / passed / failed / errors / skipped, the skip reasons with
                                counts, every skipped sealing or conformance test by name, every red test by name);
                                exit 1 when a test is red, nothing ran, or a test file did not import
  python3 ci/suite.py collect   the collection check (diag/suites-main-1125.md, "Discovery rule"): every directory
                                holding test_*.py / *_test.py / *.test.{ts,js,mjs} / *.spec.* / *.bats (and every
                                script offering a self-test) is run by a suite here; every suite here is a CI step
                                (JH_CI_SUITES, set by the collect step; .woodpecker/ci.yaml too when it is present);
                                every Python suite collects > 0 tests with no import error
  python3 ci/suite.py list      the suites

Stdlib only. CI runs it in ci-dagger's python:3.12-slim-bookworm (no .git: ci-dagger never mounts it; no lab tree,
no /data, no sibling ../hegemon). Tests that need those skip with a reason saying so (they still run on the devbox).
Nothing here is imported by the lineage code; the lane bundle (stage/box.py SRC_PATHS / KIT_PATHS) does not carry ci/.
"""
from __future__ import annotations

import collections
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# name -> (kind, path, top): kind py = unittest discover -s path [-t top]; node = node --test path/*.test.ts;
# cmd = a self-test script (top = argv)
SUITES: dict[str, tuple] = {
    "fleet": ("py", "fleet/tests", "."),
    "vault": ("py", "vault/tests", "."),
    "floor": ("py", "floor/tests", "."),
    "stage": ("py", "stage/tests", "."),
    "tasks-kit": ("py", "tasks/kit/tests", "."),
    "tasks": ("py", "tasks/tests", "."),
    "veil": ("py", "veil/tests", "."),
    "night": ("py", "night/tests", "."),
    "scripts": ("py", "scripts/tests", None),          # a namespace dir (no __init__.py): discover -s only
    "vla": ("py", "vla/tests", "."),
    "data": ("py", "data/multiscene/tests", "."),
    "vlm": ("py", "vlm/tests", "."),
    "sim": ("py", "sim/tests", "."),
    "tools": ("py", "tools/tests", None),          # a namespace dir (tools/overlapfix; numpy/pxr cases skip without them)
    "pack": ("node", "pack/test", None),
    "timing-selftest": ("cmd", "scripts/timing.py", ["python3", "scripts/timing.py", "selftest"]),
    "veil-lint": ("cmd", "scripts/veil-lint.sh",
                  ["bash", "-c", "bash scripts/veil-lint.sh --self-test && bash scripts/veil-lint.sh"]),
}

# a skipped test whose id or reason says sealing / conformance is always named in the skipped line
NAMED = re.compile(r"seal|conformance|heldout|held-out|held out", re.I)
# a skip for a missing environment (git history, lab tree, /data, $HOME state, real runs, sibling checkout):
# these tests never run in CI, only on the devbox
ENV_SKIP = re.compile(r"git|history|lab tree|/data|\$HOME|~/|real run|real ref|recorded|this machine|sibling|"
                      r"hegemon core|lineage[- ]\d|seed|physical-ai-lab|not on this|clone|devbox|as a user|root|sudo", re.I)


def short(tid: str) -> str:
    return tid.split(" ")[0]


def reason_groups(skips: list[tuple[str, str]]) -> tuple[str, list[str], list[str]]:
    """-> (the 'skipped: N, reasons: ...' line, environment-skipped ids, sealing/conformance-skipped ids)."""
    by = collections.OrderedDict()
    for tid, why in skips:
        by.setdefault(why.strip() or "(no reason)", []).append(tid)
    parts, env, named = [], [], []
    for why, tids in sorted(by.items(), key=lambda kv: -len(kv[1])):
        hit = [t for t in tids if NAMED.search(t) or NAMED.search(why)]
        named += hit
        if ENV_SKIP.search(why):
            env += tids
        parts.append(f'"{why[:140]}" x{len(tids)}' + (f" [{', '.join(hit)}]" if hit else ""))
    return f"skipped: {len(skips)}, reasons: " + ("; ".join(parts) if parts else "none"), env, named


def summary(name: str, where: str, ran: int, failed: list[str], errored: list[str], skips: list[tuple[str, str]],
            extra: list[str], other_bad: list[str]) -> int:
    line, env, named = reason_groups(skips)
    passed = ran - len(failed) - len(errored) - len(skips)
    red = bool(failed or errored or other_bad or ran == 0)
    print("\n" + "=" * 100)
    print(f"SUITE {name} ({where}): ran {ran}, passed {passed}, failed {len(failed)}, errors {len(errored)}, "
          f"skipped {len(skips)} -> {'RED' if red else 'GREEN'}")
    print(line)
    print(f"not run in CI (needs git history / lab tree / /data / $HOME / a sibling checkout): {len(env)}"
          + (f" [{', '.join(env)}]" if env else ""))
    if named:
        print(f"sealing/conformance tests skipped here: {len(named)} [{', '.join(named)}]")
    for x in extra:
        print(x)
    for t in failed:
        print(f"RED (fail): {t}")
    for t in errored:
        print(f"RED (error): {t}")
    for x in other_bad:
        print(f"RED: {x}")
    if ran == 0:
        print("RED: this suite ran 0 tests")
    print("=" * 100)
    return 1 if red else 0


# ------------------------------------------------------------------------------------------------ python suites
def py_load(start: str, top: str | None) -> tuple[unittest.TestSuite, list[str]]:
    os.chdir(REPO)
    if sys.path and Path(sys.path[0]).resolve() == Path(__file__).resolve().parent:
        sys.path[0] = str(REPO)          # as `python -m unittest` from the repo root: the root, not ci/, is on sys.path
    elif str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    loader = unittest.TestLoader()
    suite = loader.discover(start, pattern="test*.py", top_level_dir=str(REPO / top) if top else None)
    broken = []

    def walk(s):
        for t in s:
            if isinstance(t, unittest.TestSuite):
                walk(t)
            elif type(t).__name__ in ("_FailedTest", "ModuleImportFailure"):
                broken.append(t.id())
    walk(suite)
    return suite, broken


class Result(unittest.TextTestResult):
    pass


def run_py(name: str, start: str, top: str | None) -> int:
    suite, broken = py_load(start, top)
    r = unittest.TextTestRunner(stream=sys.stdout, verbosity=2, resultclass=Result).run(suite)
    sys.stdout.flush()
    failed = [short(str(t.id())) for t, _ in r.failures] + [f"{t.id()} (unexpected success)" for t in r.unexpectedSuccesses]
    errored = [short(str(t.id())) for t, _ in r.errors]
    skips = [(short(str(t.id())), str(why)) for t, why in r.skipped]
    extra = [f"expected failures: {len(r.expectedFailures)}"] if r.expectedFailures else []
    other = [f"import error: {b}" for b in broken]
    # the passed count excludes expected failures (they are counted under 'ran')
    ran = r.testsRun - len(r.expectedFailures)
    return summary(name, f"python -m unittest discover -s {start}" + (f" -t {top}" if top else ""), ran, failed,
                   errored, skips, extra, other)


def collect_py(start: str, top: str | None) -> tuple[int, list[str]]:
    suite, broken = py_load(start, top)
    return suite.countTestCases(), broken


# ------------------------------------------------------------------------------------------------ node suite
IMPORT_RE = re.compile(r"""^\s*(?:import|export)\s+(?!type\b)(?P<what>[^;]*?)\s+from\s+["'](?P<spec>[^"']+)["']"""
                       r"""|^\s*import\s+["'](?P<bare>[^"']+)["']"""
                       r"""|\bimport\(\s*["'`](?P<dyn>[^"'`?$]+)""", re.M | re.S)


def needs_core(f: Path, core_parent: Path, seen: dict | None = None) -> bool:
    """Does the file load ../../hegemon/core (the sibling Exowatt-Labs/hegemon checkout) at run time? Type-only
    imports (`import type`, `import { type A, type B }`) are erased by node and do not count."""
    seen = {} if seen is None else seen
    f = f.resolve()
    if f in seen:
        return seen[f]
    seen[f] = False
    try:
        txt = f.read_text()
    except OSError:
        return False
    hit = False
    for m in IMPORT_RE.finditer(txt):
        spec = m.group("spec") or m.group("bare") or m.group("dyn")
        what = (m.group("what") or "").strip()
        if what.startswith("{") and all(x.strip().startswith("type ") for x in what.strip("{}").split(",") if x.strip()):
            continue
        if not spec.startswith("."):
            continue
        q = (f.parent / spec)
        if str(q.resolve()).startswith(str(core_parent.resolve()) + "/") or "/hegemon/core" in spec:
            hit = True
        elif q.suffix in (".ts", ".js", ".mjs") and needs_core(q, core_parent, seen):
            hit = True
        if hit:
            break
    seen[f] = hit
    return hit


TAP_LINE = re.compile(r"^(?P<ind>\s*)(?P<no>not )?ok \d+ - (?P<name>.*?)(?: # (?P<dir>SKIP|TODO)\b ?(?P<why>.*))?$")


def run_node(name: str, d: str) -> int:
    files = sorted((REPO / d).glob("*.test.ts"))
    core_parent = REPO.parent / "hegemon"
    vendored = os.environ.get("JH_HEGEMON_CORE_VENDORED", "")
    skipped_files = []
    extra = []
    if not (core_parent / "core").is_dir():
        skipped_files = [f for f in files if needs_core(f, core_parent)]
        files = [f for f in files if f not in skipped_files]
        extra.append(f"test files skipped: {len(skipped_files)}, reason: needs sibling ../hegemon core "
                     f"(Exowatt-Labs/hegemon, not in the CI container); files run: {len(files)} "
                     f"[{', '.join(f.name for f in files)}]")
    elif vendored:
        extra.append(f"pack tests against vendored hegemon core {vendored}")
    import shutil  # noqa: PLC0415
    if not shutil.which("node"):
        return summary(name, f"node --test {d}/*.test.ts", 0, [], [], [], extra, ["node is not installed"])
    with tempfile.TemporaryDirectory(prefix="jh-ci-tap-") as td:
        tap = Path(td) / "out.tap"
        argv = ["node", "--test", "--test-concurrency=4", "--test-reporter=spec", "--test-reporter-destination=stdout",
                "--test-reporter=tap", f"--test-reporter-destination={tap}", *[str(f.relative_to(REPO)) for f in files]]
        print("+ " + " ".join(argv[:7]) + f" <{len(files)} files>", flush=True)
        rc = subprocess.run(argv, cwd=REPO, timeout=1800).returncode if files else 0
        lines = tap.read_text().splitlines() if tap.exists() else []
    counts = {}
    for ln in lines:
        m = re.match(r"^# (tests|suites|pass|fail|cancelled|skipped|todo) (\d+)$", ln)
        if m:
            counts[m.group(1)] = int(m.group(2))
    failed, skips = [], []
    stack: list[tuple[int, str]] = []
    for ln in lines:
        m = TAP_LINE.match(ln)
        if not m:
            continue
        ind = len(m.group("ind"))
        while stack and stack[-1][0] >= ind:
            stack.pop()
        full = " > ".join([s for _, s in stack] + [m.group("name")])
        stack.append((ind, m.group("name")))
        if m.group("dir") == "SKIP":
            skips.append((full, m.group("why") or "skip"))
        elif m.group("no") and m.group("dir") != "TODO":
            failed.append(full)
    # only leaf failures: drop a failing parent whose failing child is listed
    failed = [f for f in failed if not any(g != f and g.startswith(f + " > ") for g in failed)]
    ran = counts.get("tests", 0)
    if counts.get("skipped", 0) != len(skips):   # nested skips: trust the reporter's total, keep what was named
        skips += [("(unnamed)", "skip")] * max(0, counts.get("skipped", 0) - len(skips))
    other = [] if rc == 0 or failed else [f"node --test exited {rc}"]
    if counts.get("cancelled"):
        other.append(f"cancelled: {counts['cancelled']}")
    if skipped_files and not files:
        other.append("every file needs the hegemon core: nothing ran")
    return summary(name, f"node --test --test-concurrency=4 {d}/*.test.ts", ran, failed, [],
                   skips, extra, other)


# ------------------------------------------------------------------------------------------------ self-tests
def run_cmd(name: str, script: str, argv: list[str]) -> int:
    print("+ " + " ".join(argv), flush=True)
    rc = subprocess.run(argv, cwd=REPO, timeout=1800).returncode
    return summary(name, " ".join(argv), 1, [script] if rc else [], [], [], [f"exit code {rc}"], [])


# ------------------------------------------------------------------------------------------------ collection
TEST_FILE = re.compile(r"^(test_.*\.py|.*_test\.py|.*\.test\.(ts|js|mjs)|.*\.spec\..*|.*\.bats)$")
SELF_TEST = re.compile(r"""["']--self-test["']|["']selftest["']""")
PRUNE = {".git", "node_modules", "fixtures", "__pycache__", ".venv"}


def discover() -> tuple[set[str], set[str], set[str]]:
    """-> (dirs holding test files, package.json-with-test / Cargo.toml dirs, self-test scripts), repo-relative."""
    dirs, builds, selfs = set(), set(), set()
    me = Path(__file__).resolve()
    for root, ds, fs in os.walk(REPO):
        ds[:] = [d for d in ds if d not in PRUNE and not d.startswith(".")]
        rel = Path(root).relative_to(REPO)
        for f in fs:
            p = Path(root) / f
            if TEST_FILE.match(f):
                dirs.add(str(rel))
            elif f == "Cargo.toml":
                builds.add(str(rel / f))
            elif f == "package.json":
                try:
                    if (json.loads(p.read_text()).get("scripts") or {}).get("test"):
                        builds.add(str(rel / f))
                except (OSError, ValueError):
                    pass
            elif p.suffix in (".py", ".sh") and p.resolve() != me and "tests" not in rel.parts:
                try:
                    if SELF_TEST.search(p.read_text(errors="replace")):
                        selfs.add(str(rel / f))
                except OSError:
                    pass
    return dirs, builds, selfs


def yaml_steps() -> set[str] | None:
    y = REPO / ".woodpecker" / "ci.yaml"
    if not y.exists():
        return None
    return set(re.findall(r"ci/suite\.py ([a-z][a-z0-9-]*)", y.read_text())) - {"collect"}


def collect() -> int:
    bad, notes = [], []
    dirs, builds, selfs = discover()
    covered = {v[1] for v in SUITES.values() if v[0] in ("py", "node")}
    for d in sorted(dirs):
        if not any(d == c or d.startswith(c + "/") for c in covered):
            bad.append(f"test files in {d}/ that no suite runs")
    for b in sorted(builds):
        bad.append(f"{b}: a build/test manifest that no suite runs")
    for s in sorted(selfs - {v[1] for v in SUITES.values() if v[0] == "cmd"}):
        bad.append(f"{s}: offers a self-test that no suite runs")
    for name, (kind, path, _) in SUITES.items():
        if not (REPO / path).exists():
            bad.append(f"suite {name}: {path} does not exist")
    declared = set(os.environ.get("JH_CI_SUITES", "").split()) or None
    steps = yaml_steps()
    for src, got in (("JH_CI_SUITES (the collect step's list)", declared), (".woodpecker/ci.yaml steps", steps)):
        if got is None:
            notes.append(f"{src}: not available here")
            continue
        for n in sorted(set(SUITES) - got):
            bad.append(f"suite {n} has no CI step ({src})")
        for n in sorted(got - set(SUITES)):
            bad.append(f"CI step {n} is not a suite in ci/suite.py ({src})")
    if declared is None and steps is None:
        bad.append("neither JH_CI_SUITES nor .woodpecker/ci.yaml: cannot check that every suite is a CI step")
    rows = []
    for name, (kind, path, top) in SUITES.items():
        if kind == "py":
            r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "_count", name], cwd=REPO,
                               capture_output=True, text=True, timeout=600)
            m = re.search(r"^JHCOUNT (\{.*\})$", r.stdout, re.M)
            if not m:
                bad.append(f"suite {name}: collection crashed (rc {r.returncode}): {(r.stderr or r.stdout)[-400:]}")
                continue
            c = json.loads(m.group(1))
            rows.append(f"  {name:16s} {c['n']:5d} tests  ({path})")
            if c["n"] == 0:
                bad.append(f"suite {name}: collects 0 tests")
            for b in c["broken"]:
                bad.append(f"suite {name}: import error: {b}")
        elif kind == "node":
            n = len(list((REPO / path).glob("*.test.ts")))
            rows.append(f"  {name:16s} {n:5d} files  ({path}/*.test.ts)")
            if n == 0:
                bad.append(f"suite {name}: 0 test files")
        else:
            rows.append(f"  {name:16s}     1 self-test ({path})")
    print("collection check: test dirs found " + str(len(dirs)) + ", self-test scripts " + str(len(selfs))
          + ", suites " + str(len(SUITES)))
    print("\n".join(rows))
    for n in notes:
        print("note: " + n)
    for b in bad:
        print("RED: " + b)
    print(f"COLLECT: {'RED' if bad else 'GREEN'} ({len(bad)} problem(s))")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    if argv[0] == "list":
        for n, v in SUITES.items():
            print(n, v[0], v[1])
        return 0
    if argv[0] == "collect":
        return collect()
    if argv[0] == "_count":
        kind, path, top = SUITES[argv[1]]
        import io  # noqa: PLC0415
        import contextlib  # noqa: PLC0415
        with contextlib.redirect_stdout(io.StringIO()):
            n, broken = collect_py(path, top)
        print("JHCOUNT " + json.dumps({"n": n, "broken": broken}))
        return 0
    name = argv[0]
    if name not in SUITES:
        print(f"unknown suite {name}; known: {', '.join(SUITES)}")
        return 2
    kind, path, top = SUITES[name]
    if kind == "py":
        return run_py(name, path, top)
    if kind == "node":
        return run_node(name, path)
    return run_cmd(name, path, top)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
