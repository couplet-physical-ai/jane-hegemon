#!/usr/bin/env python3
"""Push guard: reject a push to jane-hegemon main that undoes other workers' recent work (stale-tree commits).

Why: on Nov 23 21:12Z commit 0daceb2 was made from a stale working tree (a soft reset onto origin/main, then
`git add -A`) and silently reverted ~400 files other workers had pushed in the previous hour (repaired by 45db384).

Usage:
    python3 scripts/push_guard.py [<remote sha>..<local sha>]      # default origin/main..HEAD (fetch first)
    python3 scripts/push_guard.py --pre-push <remote name> <url>    # git pre-push hook mode (stdin: ref lines)

For every commit C in the range, with first parent P and a look-back window W = the first-parent history of P
(last 300 commits, cut at 72 h before P's commit time), it flags:
  revert     C sets file F to a blob F had at an earlier ancestor in W while P's blob differs (C puts F back to an
             old version), and the commit that last changed F (X) is not one of the pushed commits.
  deletion   C deletes F and F was added/modified in W by a commit outside the pushed range.
  partial    C modifies F and removes >= 5 non-blank lines that a commit X among W's last 50 (outside the range)
             added to F (exact line match; only files such X touched), and those are >= 95 % of X's lines still in
             P (an honest edit rewrites part of someone's lines; a stale tree takes all of them out. With the bare
             >= 5-line rule 20 of the last 150 commits on main were false positives).
  stale-base the remote tip is not an ancestor of the pushed tip (or unknown locally): fetch and rebase first.
  size       (warning only) one commit touches > 150 files outside tasks/T*/.

Revert of a revert (a repair like 45db384): a revert/deletion/partial flag on F is dropped when X, the commit
being undone, itself reverted F (its blob of F was an older blob of F, or it deleted F). So restoring files that a
stale-tree commit clobbered passes without ceremony. Any other intended revert or deletion names itself with a line
`Push-guard: allow <reason>` in its commit message; JH_PUSH_GUARD_ALLOW="<reason>" exempts one whole push.

Exit 1 when anything but a warning is flagged, else 0. Internal errors (git failure, > 20 s) FAIL OPEN: a loud
warning line and exit 0, so a guard bug never stops the workers.

Push lock (checked FIRST, before everything above): $JH_ROOT/driver/PUSH-LOCK (JH_ROOT default /data/jane-hegemon;
JH_PUSH_LOCK=<file> overrides) lists repo-relative paths, one per line (`*` within a segment, `**` across; a plain
path also covers everything under it), then `#` and the reason; `#` lines are comments. A push whose commits
(first-parent and merged-in, every commit in the range plus the range's net diff) add/modify/delete/rename a locked
path is REFUSED (exit 1), on every ref of the hook path too. No `Push-guard: allow` line, no JH_PUSH_GUARD_ALLOW and
no warn-only checkout lifts it: only removing the line does. An absent or empty lock file = no lock. The lock FAILS
CLOSED: a lock file that exists but cannot be read or parsed, or a git error while listing the pushed paths = REFUSE.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

ZERO = "0" * 40
WINDOW_COMMITS = 300
WINDOW_SECONDS = 72 * 3600
PARTIAL_COMMITS = 50
PARTIAL_MIN_LINES = 5
PARTIAL_COVER = 0.95  # share of X's surviving lines C must remove (back-test: honest edits <= 0.93)
SIZE_WARN_FILES = 150
BUDGET_S = 20.0
ALLOW_RE = re.compile(r"^\s*Push-guard:\s*allow\b\s*(.*)$", re.I | re.M)
TASK_RE = re.compile(r"^tasks/T[^/]*/")
URL_RE = re.compile(os.environ.get("JH_PUSH_GUARD_URL_RE", r"jane-hegemon(\.git)?/?$"))
HOME = Path.home()
# pushers that are automated (the lineage driver's ledger / Vault-record commits): flags are reported, never block
WARN_ONLY_TOPLEVELS = {
    str(Path(os.environ.get("JH_LIVE_CHECKOUT", HOME / "src/jane-hegemon")).resolve()),
    str(Path(os.environ.get("JH_DRIVER_CHECKOUT", "/data/jane-hegemon/driver-checkout")).resolve()),
}


class GuardError(Exception):
    pass


class Git:
    def __init__(self, cwd: str | None, budget: float = BUDGET_S):
        self.cwd = cwd
        self.deadline = time.monotonic() + budget

    def __call__(self, *args: str, ok_codes=(0,)) -> str:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise GuardError(f"time budget ({BUDGET_S:.0f} s) exceeded")
        try:
            r = subprocess.run(["git", *args], cwd=self.cwd, capture_output=True, timeout=left,
                               env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"})
        except subprocess.TimeoutExpired:
            raise GuardError(f"git {args[0]} timed out (budget {BUDGET_S:.0f} s)")
        if r.returncode not in ok_codes:
            raise GuardError(f"git {' '.join(args[:3])} failed ({r.returncode}): "
                             f"{r.stderr.decode('utf-8', 'replace').strip()[-200:]}")
        return r.stdout.decode("utf-8", "replace") if ok_codes == (0,) else str(r.returncode)


# ---------------------------------------------------------------- history parsing
class Commit:
    __slots__ = ("sha", "ct", "at", "subject", "changes")

    def __init__(self, sha, ct, at, subject):
        self.sha, self.ct, self.at, self.subject = sha, int(ct), int(at), subject
        self.changes: dict[str, tuple[str, str, str]] = {}  # path -> (old blob, new blob, status)

    def label(self) -> str:
        return (f"{self.sha[:7]} ({time.strftime('%b %d %H:%MZ', time.gmtime(self.at))}) "
                f"{self.subject[:90]}")


def parse_raw_log(out: str) -> list[Commit]:
    """`git log -z --raw --no-renames --format=%x01%H %ct %at %s` -> commits (newest first)."""
    commits: list[Commit] = []
    for chunk in out.split("\x01")[1:]:
        head, _, rest = chunk.partition("\n")
        parts = head.split(" ", 3)
        c = Commit(parts[0], parts[1], parts[2], parts[3].rstrip("\x00") if len(parts) > 3 else "")
        toks = rest.split("\x00")
        i = 0
        while i < len(toks):
            t = toks[i].strip("\n")
            if t.startswith(":") and i + 1 < len(toks):
                f = t[1:].split()
                if len(f) >= 5:
                    c.changes[toks[i + 1]] = (f[2], f[3], f[4][0])
                i += 2
            else:
                i += 1
        commits.append(c)
    return commits


def first_parent_log(git: Git, rev: str, n: int) -> list[Commit]:
    out = git("log", "-z", "--first-parent", "--diff-merges=first-parent", "--raw", "--no-renames", "--no-abbrev",
              f"-n{n}", "--format=%x01%H %ct %at %s", rev)
    return parse_raw_log(out)


def parse_patch(out: str) -> dict[str, dict[str, tuple[list[str], list[str]]]]:
    """`git log -p -U0 --format=%x01%H` -> {commit: {path: (added lines, removed lines)}}."""
    res: dict[str, dict[str, tuple[list[str], list[str]]]] = {}
    for chunk in out.split("\x01")[1:]:
        lines = chunk.split("\n")
        sha = lines[0].strip()
        files = res.setdefault(sha, {})
        path, add, rem, i = None, None, None, 1
        old_path = None
        while i < len(lines):
            ln = lines[i]
            if ln.startswith("diff --git "):
                path, old_path = None, None
            elif ln.startswith("--- ") and path is None:
                old_path = ln[6:] if ln.startswith("--- a/") else None
            elif ln.startswith("+++ ") and path is None:
                path = ln[6:] if ln.startswith("+++ b/") else old_path
                add, rem = files.setdefault(path, ([], []))
            elif ln.startswith("@@") and path is not None:
                m = re.match(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@", ln)
                nr = int(m.group(1)) if m and m.group(1) is not None else 1
                na = int(m.group(2)) if m and m.group(2) is not None else 1
                j = i + 1
                while (nr or na) and j < len(lines):
                    c = lines[j]
                    if c.startswith("-") and nr:
                        rem.append(c[1:]); nr -= 1
                    elif c.startswith("+") and na:
                        add.append(c[1:]); na -= 1
                    j += 1
                i = j
                continue
            i += 1
    return res


# ---------------------------------------------------------------- the checks
def reverts_file(x: Commit, path: str, older: list[Commit]) -> bool:
    """Did commit x itself undo F (old blob restored, or a deletion of a file changed before it)?"""
    old, new, st = x.changes[path]
    if st == "D":
        return any(path in c.changes for c in older)
    earlier = set()
    for c in older:
        if path in c.changes:
            earlier.update(c.changes[path][:2])
    earlier.discard(ZERO)
    earlier.discard(old)
    return new in earlier


def check_commit(git: Git, c: Commit, window: list[Commit], in_range: set[str]) -> list[str]:
    """Flags (strings) for commit c against its look-back window (first-parent history of its parent, newest first)."""
    flags: list[str] = []
    hist: dict[str, list[int]] = {}
    for k, w in enumerate(window):
        for p in w.changes:
            hist.setdefault(p, []).append(k)

    done: set[str] = set()
    renamed: set[str] | None = None
    for path, (old, new, st) in c.changes.items():
        idx = hist.get(path)
        if not idx:
            continue
        x = window[idx[0]]  # the commit that last changed F before c
        if x.sha in in_range:
            continue
        if reverts_file(x, path, window[idx[0] + 1:]):
            continue  # undoing a revert: a repair
        if st == "D":
            if renamed is None:  # a rename is a delete + add; only look when a deletion would be flagged
                out = git("diff-tree", "-r", "-M", "--diff-filter=R", "--name-status", "-z", window[0].sha, c.sha)
                toks = out.split("\x00")
                renamed = {toks[i + 1] for i, t in enumerate(toks) if t.startswith("R") and i + 1 < len(toks)}
            if path in renamed:
                continue
            others = [window[k] for k in idx if window[k].sha not in in_range]
            flags.append(f"deletion  {path}: deleted; changed {len(others)}x in the window, last by {x.label()}")
            done.add(path)
            continue
        blobs_at = {}  # blob -> newest window commit index where F had it (excluding P's current blob)
        for k in idx:
            o, n, _ = window[k].changes[path]
            for b, kk in ((n, k), (o, k + 0.5)):
                if b != ZERO and b != old and b not in blobs_at:
                    blobs_at[b] = kk
        if new in blobs_at:
            k = blobs_at[new]
            undone = [window[j] for j in idx if j < k and window[j].sha not in in_range]
            when = ("before " if k != int(k) else "at ") + window[int(k)].sha[:7]
            flags.append(f"revert    {path}: put back to its version {when}, undoing {len(undone)} later "
                         f"commit(s), last {x.label()}")
            done.add(path)

    # partial reverts: lines added by a recent outside commit X to F, removed again by c
    recent = [w for w in window[:PARTIAL_COMMITS] if w.sha not in in_range]
    cand = sorted(p for p, (_, _, st) in c.changes.items()
                  if st == "M" and p not in done and any(p in w.changes for w in recent))
    if cand:
        cand_skip = set()
        for p in cand:
            k = hist[p][0]
            if window[k].sha not in in_range and reverts_file(window[k], p, window[k + 1:]):
                cand_skip.add(p)
        cand = [p for p in cand if p not in cand_skip]
    if cand:
        parent = window[0].sha
        mine = parse_patch("\x01" + c.sha + "\n" + git("diff", "-U0", "--no-renames", "--no-color",
                                                      "--no-ext-diff", parent, c.sha, "--", *cand))
        theirs = parse_patch(git("log", "-p", "-U0", "--first-parent", "--diff-merges=first-parent", "--no-renames",
                                 "--no-color", "--no-ext-diff", f"-n{PARTIAL_COMMITS}", "--format=%x01%H", parent,
                                 "--", *cand))
        mine = mine.get(c.sha, {})
        by_sha = {w.sha: w for w in recent}
        for p in cand:
            removed = {ln for ln in mine.get(p, ([], []))[1] if ln.strip()}
            if len(removed) < PARTIAL_MIN_LINES:
                continue
            live = None  # P's lines of F, read once and only when needed
            best = None
            for sha, files in theirs.items():
                if sha not in by_sha or p not in files:
                    continue
                added = {ln for ln in files[p][0] if ln.strip()}
                hit = removed & added
                if len(hit) < PARTIAL_MIN_LINES:
                    continue
                if live is None:
                    live = set(git("show", f"{parent}:{p}").split("\n"))
                still = added & live  # X's lines still in P
                # an honest edit rewrites a part of X's lines; a stale tree takes out (nearly) all of them
                if len(hit) >= PARTIAL_COVER * len(still) and (best is None or len(hit) > best[0]):
                    best = (len(hit), by_sha[sha], len(still))
            if best:
                flags.append(f"partial   {p}: removes {best[0]} of the {best[2]} lines added by {best[1].label()}")
    return flags


def collapse(flags: list[str]) -> list[str]:
    """Non-task files first, one line each; task-package files folded into one line per (kind, package, undone)."""
    plain, groups = [], {}
    for f in flags:
        kind, rest = f.split(None, 1)
        path, _, what = rest.partition(": ")
        m = TASK_RE.match(path)
        if not m:
            plain.append(f)
            continue
        what = re.sub(r"changed \d+x in the window, ", "", what)
        groups.setdefault((kind, m.group(0), what), []).append(path)
    folded = [f"{k:<9} {pkg} ({len(ps)} file{'s' if len(ps) > 1 else ''}): {what}"
              for (k, pkg, what), ps in groups.items()]
    return plain + folded


def size_warning(c: Commit) -> str | None:
    n = sum(1 for p in c.changes if not TASK_RE.match(p))
    return f"size      {n} files changed outside tasks/T*/ (> {SIZE_WARN_FILES}): check it is all yours" \
        if n > SIZE_WARN_FILES else None


def run(git: Git, remote: str, local: str) -> tuple[int, list[str]]:
    """-> (exit code, output lines)."""
    out: list[str] = []
    local_sha = git("rev-parse", "--verify", local + "^{commit}").strip()
    blocked = False
    remote_sha = None
    if remote and remote != ZERO:
        try:
            remote_sha = git("rev-parse", "--verify", "--quiet", remote + "^{commit}").strip()
        except GuardError:
            remote_sha = None
        if not remote_sha:
            out.append(f"push-guard: stale-base  the remote tip {remote[:12]} is not in this clone: "
                       "git fetch origin && git rebase origin/main, then push again")
            return 1, out
        if git("merge-base", "--is-ancestor", remote_sha, local_sha, ok_codes=(0, 1)) != "0":
            out.append(f"push-guard: stale-base  {local_sha[:7]} does not contain the remote tip {remote_sha[:7]}: "
                       "rebase first (git fetch origin && git rebase origin/main)")
            return 1, out
    rng = git("rev-list", "--topo-order", local_sha, *(["--not", remote_sha] if remote_sha else ["-n1"])).split()
    if not rng:
        return 0, out
    in_range = set(rng)
    allow_env = os.environ.get("JH_PUSH_GUARD_ALLOW", "").strip()
    if allow_env:
        out.append(f"push-guard: ALLOWED by JH_PUSH_GUARD_ALLOW: {allow_env} ({len(rng)} commit(s) unchecked)")
        return 0, out
    bodies = git("log", "--no-walk=unsorted", "--format=%x01%H%n%B", *rng)
    allow = {}
    for chunk in bodies.split("\x01")[1:]:
        sha, _, body = chunk.partition("\n")
        m = ALLOW_RE.search(body)
        if m:
            allow[sha.strip()] = m.group(1).strip() or "(no reason given)"
    # one first-parent log of the pushed tip covers every commit on that chain
    chain = first_parent_log(git, local_sha, WINDOW_COMMITS + len(rng) + 1)
    pos = {cm.sha: k for k, cm in enumerate(chain)}
    for sha in reversed(rng):  # oldest first
        if sha in pos:
            k = pos[sha]
            c, window = chain[k], chain[k + 1:k + 1 + WINDOW_COMMITS]
        else:  # a side-branch commit: its own log
            sub = first_parent_log(git, sha, WINDOW_COMMITS + 1)
            c, window = sub[0], sub[1:]
        if not window:
            continue
        cutoff = window[0].ct - WINDOW_SECONDS
        window = [w for w in window if w.ct >= cutoff] or window[:1]
        if sha in allow:
            out.append(f"push-guard: {c.label()}\n  allowed: Push-guard: allow {allow[sha]}")
            continue
        flags = check_commit(git, c, window, in_range)
        warn = size_warning(c)
        if flags or warn:
            out.append(f"push-guard: {c.label()}")
            flags = collapse(flags)
            shown = flags[:30]
            out += [f"  {f}" for f in shown]
            if len(flags) > len(shown):
                out.append(f"  ... and {len(flags) - len(shown)} more")
            if warn:
                out.append(f"  WARNING {warn}")
        blocked |= bool(flags)
    if blocked:
        out.append("push-guard: REJECTED. This looks like a stale tree undoing other workers' commits. "
                   "Fix: git fetch origin && git rebase origin/main, check `git diff --stat origin/main...HEAD` lists "
                   "only your files. An intended revert/deletion: add a line `Push-guard: allow <reason>` to that "
                   "commit's message. Never push with --no-verify.")
    return (1 if blocked else 0), out


# ---------------------------------------------------------------- push lock (fails closed)
class LockError(Exception):
    pass


def lock_path() -> Path:
    env = os.environ.get("JH_PUSH_LOCK", "").strip()
    if env:
        return Path(env)
    return Path(os.environ.get("JH_ROOT", "/data/jane-hegemon")) / "driver" / "PUSH-LOCK"


def lock_regex(pat: str) -> re.Pattern:
    """`**` crosses `/`, `*` and `?` stay within one segment; a plain path (or `dir/`) also covers what is under it."""
    glob = any(ch in pat for ch in "*?[")
    pat = pat.rstrip("/") if not glob else pat
    out, i = "", 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out += "(?:.*/)?"; i += 3
        elif pat.startswith("**", i):
            out += ".*"; i += 2
        elif pat[i] == "*":
            out += "[^/]*"; i += 1
        elif pat[i] == "?":
            out += "[^/]"; i += 1
        else:
            out += re.escape(pat[i]); i += 1
    return re.compile(out + ("" if glob else "(?:/.*)?") + r"\Z", re.S)


def load_lock(path: Path) -> list[tuple[str, re.Pattern, str]]:
    """-> [(pattern, regex, reason)]; [] when the file is absent or has no path line. LockError: exists, unusable."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return []
    except OSError as e:
        raise LockError(f"cannot read it: {type(e).__name__}: {e}")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise LockError(f"cannot parse it: not UTF-8 ({e})")
    locks = []
    for n, ln in enumerate(text.splitlines(), 1):
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        pat, _, reason = s.partition("#")
        pat = pat.strip()
        if not pat or any(ch.isspace() for ch in pat) or pat.startswith("/") or ".." in pat.split("/"):
            raise LockError(f"cannot parse line {n}: {s[:120]!r} (want: <repo-relative path> # <reason>)")
        try:
            rx = lock_regex(pat)
        except re.error as e:
            raise LockError(f"cannot parse line {n}: {s[:120]!r}: {e}")
        locks.append((pat, rx, reason.strip() or "(no reason given)"))
    return locks


def range_paths(git: Git, remote: str | None, local: str) -> tuple[list[tuple[str, str, list[str]]], list[str]]:
    """-> ([(sha, subject, paths) per pushed commit, merges by first parent], the range's net changed paths).
    remote None: the commits on no remote-tracking ref (a new branch or an unknown remote tip)."""
    local_sha = git("rev-parse", "--verify", local + "^{commit}").strip()
    remote_sha = None
    if remote and remote != ZERO:
        try:
            remote_sha = git("rev-parse", "--verify", "--quiet", remote + "^{commit}").strip() or None
        except GuardError:
            remote_sha = None
    excl = ["--not", remote_sha] if remote_sha else ["--not", "--remotes"]
    out = git("log", "-z", "--name-only", "--no-renames", "--diff-merges=first-parent", "--format=%x01%H%x00%s",
              local_sha, *excl)
    commits = []
    for chunk in out.split("\x01")[1:]:
        sha, _, rest = chunk.partition("\x00")
        subject, _, names = rest.partition("\x00")
        commits.append((sha.strip(), subject, [t.strip("\n") for t in names.split("\x00") if t.strip("\n")]))
    net: list[str] = []
    if remote_sha and commits:
        net = [t for t in git("diff", "--name-only", "--no-renames", "-z", f"{remote_sha}...{local_sha}")
               .split("\x00") if t]
    return commits, net


def lock_check(ranges: list[tuple[str | None, str]]) -> tuple[int, list[str]]:
    """ranges: [(remote or None, local)]. -> (1 refused | 0, lines). Fails CLOSED once a lock file with a path exists."""
    lf = lock_path()
    try:
        locks = load_lock(lf)
    except LockError as e:
        return 1, [f"push-guard: REFUSED by the push lock ({lf}): the lock file exists but {e}. The lock fails closed: "
                   "tell Hegemon. No allow line applies."]
    if not locks:
        return 0, []
    out: list[str] = []
    try:
        git = Git(None)
        for remote, local in ranges:
            commits, net = range_paths(git, remote, local)
            seen: set[str] = set()
            for sha, subject, paths in reversed(commits):  # oldest first
                for p in paths:
                    if p in seen:
                        continue
                    for pat, rx, reason in locks:
                        if rx.match(p):
                            seen.add(p)
                            out.append(f"push-guard: REFUSED by the push lock ({lf}): {p} in {sha[:10]} {subject[:90]}: "
                                       f"{reason}. Only Hegemon lifts it (removes the line). No allow line applies.")
                            break
            for p in net:
                if p not in seen and any(rx.match(p) for _, rx, _ in locks):
                    seen.add(p)
                    sha, subject = (commits[0][0], commits[0][1]) if commits else (local, "")
                    reason = next(r for _, rx, r in locks if rx.match(p))
                    out.append(f"push-guard: REFUSED by the push lock ({lf}): {p} in {sha[:10]} {subject[:90]}: "
                               f"{reason}. Only Hegemon lifts it (removes the line). No allow line applies.")
    except Exception as e:  # noqa: BLE001 - the lock fails closed
        msg = str(e) if isinstance(e, GuardError) else f"{type(e).__name__}: {e}"
        return 1, [f"push-guard: REFUSED by the push lock ({lf}): cannot list the pushed paths ({msg}). The lock "
                   "fails closed. No allow line applies."]
    return (1 if out else 0), out


def fail_open(msg: str) -> int:
    print(f"push-guard: WARNING internal error, push ALLOWED UNCHECKED: {msg}", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] != ["--pre-push"]:  # the push lock first: it fails closed and nothing lifts it
        rng = argv[0] if argv and not argv[0].startswith("-") else "origin/main..HEAD"
        remote, sep, local = rng.partition("..")
        if not sep:
            remote, local = rng + "^", rng
        code, out = lock_check([(remote, local or "HEAD")])
        for ln in out:
            print(ln, file=sys.stderr)
        if code:
            return 1
    try:
        if argv[:1] == ["--pre-push"]:
            return pre_push(argv[1] if len(argv) > 1 else "", argv[2] if len(argv) > 2 else "")
        git = Git(None)
        rng = argv[0] if argv and not argv[0].startswith("-") else "origin/main..HEAD"
        remote, sep, local = rng.partition("..")
        if not sep:
            remote, local = rng + "^", rng
        code, out = run(git, remote, local or "HEAD")
        for ln in out:
            print(ln, file=sys.stderr)
        if code == 0 and not out:
            print("push-guard: ok", file=sys.stderr)
        return code
    except GuardError as e:
        return fail_open(str(e))
    except Exception as e:  # noqa: BLE001 - a guard bug must not stop the workers
        return fail_open(f"{type(e).__name__}: {e}")


def pre_push(name: str, url: str) -> int:
    lines = sys.stdin.read().splitlines()
    if not URL_RE.search(url or ""):
        return 0
    # the push lock first, on every pushed ref (not only main); no warn-only checkout lifts it
    pushed = [(f[3] if f[3] != ZERO else None, f[1]) for f in (ln.split() for ln in lines)
              if len(f) == 4 and f[1] != ZERO]
    if pushed:
        lcode, lout = lock_check(pushed)
        for o in lout:
            print(o, file=sys.stderr)
        if lcode:
            return 1
    git = Git(None)
    code = 0
    for ln in lines:
        f = ln.split()
        if len(f) != 4 or f[2] != "refs/heads/main" or f[1] == ZERO:
            continue
        c, out = run(git, f[3], f[1])
        for o in out:
            print(o, file=sys.stderr)
        code |= c
    if code:
        top = git("rev-parse", "--show-toplevel").strip()
        if str(Path(top).resolve()) in WARN_ONLY_TOPLEVELS or os.environ.get("JH_PUSH_GUARD_WARN_ONLY"):
            print(f"push-guard: warn-only in {top} (automated pusher): push allowed", file=sys.stderr)
            return 0
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
