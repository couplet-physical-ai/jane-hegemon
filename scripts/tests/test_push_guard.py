"""scripts/push_guard.py on small throwaway repos (no network): stale-tree commits are flagged, honest work passes."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parents[1] / "push_guard.py"
ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "w", "GIT_AUTHOR_EMAIL": "w@x",
       "GIT_COMMITTER_NAME": "w", "GIT_COMMITTER_EMAIL": "w@x", "GIT_CONFIG_NOSYSTEM": "1",
       "HOME": tempfile.gettempdir()}
ENV.pop("JH_PUSH_GUARD_ALLOW", None)
ENV["JH_PUSH_LOCK"] = str(Path(tempfile.gettempdir()) / "jh-pg-no-such-lock" / "PUSH-LOCK")  # no lock by default
LOCK_MSG = "Only Hegemon lifts it (removes the line). No allow line applies."
DOC = "".join(f"line {i}\n" for i in range(20))
NOTE = "".join(f"D200 note {i}: a ruling\n" for i in range(8))


@unittest.skipUnless(shutil.which("git"), "needs git")
class PushGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-pg-"))
        self.repo = self.tmp / "w"
        self.repo.mkdir()
        self.t = 1_795_000_000
        self.git("init", "-q", "-b", "main")
        self.commit("base", {"a.txt": "a1\n", "docs.md": DOC, "keep.txt": "k\n"})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *a, **kw) -> str:
        r = subprocess.run(["git", *a], cwd=self.repo, env={**ENV, **kw.get("env", {})}, capture_output=True,
                           text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def commit(self, msg: str, files: dict[str, str | None], tree_from: str | None = None) -> str:
        """files: path -> content (None deletes). tree_from: start the work tree from that commit (a stale tree)."""
        if tree_from:
            self.git("read-tree", "-u", "--reset", tree_from)
        for p, body in files.items():
            f = self.repo / p
            if body is None:
                self.git("rm", "-q", p)
            else:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(body)
        self.git("add", "-A")
        self.t += 60
        d = f"@{self.t} +0000"
        self.git("commit", "-q", "--allow-empty", "-m", msg, env={"GIT_AUTHOR_DATE": d, "GIT_COMMITTER_DATE": d})
        return self.git("rev-parse", "HEAD")

    def guard(self, rng: str, env: dict | None = None, args=(), stdin: str = "", cwd=None):
        r = subprocess.run([sys.executable, str(GUARD), *args, *([rng] if rng else [])], cwd=cwd or self.repo,
                           env={**ENV, **(env or {})}, input=stdin, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stderr + r.stdout

    # ---- stale tree
    def test_stale_tree_commit_flagged(self):
        old = self.git("rev-parse", "HEAD")
        self.commit("other: a2, new b, a note", {"a.txt": "a2\n", "b.txt": "b\n", "docs.md": DOC + NOTE})
        base = self.git("rev-parse", "HEAD")
        # the stale worker: soft reset onto main with the old tree, adds its own file, `git add -A`
        bad = self.commit("mine", {"mine.txt": "m\n"}, tree_from=old)
        code, out = self.guard(f"{base}..{bad}")
        self.assertEqual(code, 1, out)
        self.assertIn("revert    a.txt", out)
        self.assertIn("deletion  b.txt", out)
        self.assertIn("revert    docs.md", out)
        self.assertIn("REJECTED", out)
        self.assertNotIn("mine.txt", out)

    def test_partial_revert_flagged(self):
        self.commit("other: a note", {"docs.md": DOC + NOTE})
        base = self.git("rev-parse", "HEAD")
        bad = self.commit("mine: my own line, the note lost", {"docs.md": DOC + "my own ruling\n"})
        code, out = self.guard(f"{base}..{bad}")
        self.assertEqual(code, 1, out)
        self.assertIn("partial   docs.md: removes 8 of the 8 lines", out)

    def test_partial_edit_of_some_lines_passes(self):
        self.commit("other: a note", {"docs.md": DOC + NOTE})
        base = self.git("rev-parse", "HEAD")
        edited = DOC + "".join(f"D200 note {i}: {'a ruling' if i < 2 else 'reworded'}\n" for i in range(8))
        c = self.commit("mine: reword six lines", {"docs.md": edited})
        self.assertEqual(self.guard(f"{base}..{c}")[0], 0)

    # ---- honest work
    def test_honest_edit_new_file_rename_pass(self):
        self.commit("other: a2", {"a.txt": "a2\n", "b.txt": "b\n"})
        base = self.git("rev-parse", "HEAD")
        self.commit("mine: edit a", {"a.txt": "a3\n", "new.txt": "n\n"})
        self.git("mv", "b.txt", "c.txt")
        tip = self.commit("mine: rename b", {})
        code, out = self.guard(f"{base}..{tip}")
        self.assertEqual(code, 0, out)

    def test_deleting_own_file_from_the_same_range_passes(self):
        base = self.git("rev-parse", "HEAD")
        self.commit("mine: add scratch", {"scratch.txt": "s\n"})
        tip = self.commit("mine: drop scratch", {"scratch.txt": None})
        code, out = self.guard(f"{base}..{tip}")
        self.assertEqual(code, 0, out)

    def test_reverting_own_earlier_commit_in_range_passes(self):
        base = self.git("rev-parse", "HEAD")
        self.commit("mine: a2", {"a.txt": "a2\n"})
        tip = self.commit("mine: back to a1", {"a.txt": "a1\n"})
        self.assertEqual(self.guard(f"{base}..{tip}")[0], 0)

    def test_repair_of_a_stale_commit_passes(self):
        old = self.git("rev-parse", "HEAD")
        good = self.commit("other: a2, b", {"a.txt": "a2\n", "b.txt": "b\n", "docs.md": DOC + NOTE})
        bad = self.commit("stale", {"mine.txt": "m\n"}, tree_from=old)
        fix = self.commit("repair", {"mine.txt": "m\n"}, tree_from=good)
        code, out = self.guard(f"{bad}..{fix}")
        self.assertEqual(code, 0, out)

    # ---- exemptions
    def test_allow_line_exempts_that_commit(self):
        old = self.git("rev-parse", "HEAD")
        self.commit("other: a2", {"a.txt": "a2\n", "b.txt": "b\n"})
        base = self.git("rev-parse", "HEAD")
        tip = self.commit("revert a2 and b\n\nPush-guard: allow the a2 experiment is withdrawn (D200)", {},
                          tree_from=old)
        code, out = self.guard(f"{base}..{tip}")
        self.assertEqual(code, 0, out)
        self.assertIn("allowed: Push-guard: allow the a2 experiment is withdrawn", out)

    def test_env_allow_exempts_the_push_and_is_printed(self):
        old = self.git("rev-parse", "HEAD")
        self.commit("other: a2", {"a.txt": "a2\n"})
        base = self.git("rev-parse", "HEAD")
        tip = self.commit("revert", {}, tree_from=old)
        code, out = self.guard(f"{base}..{tip}", env={"JH_PUSH_GUARD_ALLOW": "operator ruling"})
        self.assertEqual(code, 0, out)
        self.assertIn("ALLOWED by JH_PUSH_GUARD_ALLOW: operator ruling", out)

    # ---- base and size
    def test_stale_base_says_rebase(self):
        base = self.git("rev-parse", "HEAD")
        remote = self.commit("other", {"x.txt": "x\n"})
        self.git("checkout", "-q", "--detach", base)
        mine = self.commit("mine", {"y.txt": "y\n"})
        code, out = self.guard(f"{remote}..{mine}")
        self.assertEqual(code, 1, out)
        self.assertIn("rebase first", out)
        code, out = self.guard(f"{'1' * 40}..{mine}")
        self.assertEqual(code, 1, out)
        self.assertIn("git fetch origin && git rebase origin/main", out)

    def test_size_is_a_warning_only(self):
        base = self.git("rev-parse", "HEAD")
        tip = self.commit("many", {f"m/f{i}.txt": "x\n" for i in range(151)})
        code, out = self.guard(f"{base}..{tip}")
        self.assertEqual(code, 0, out)
        self.assertIn("WARNING size", out)
        tip2 = self.commit("a task package", {f"tasks/T999/isaac/f{i}.txt": "x\n" for i in range(200)})
        code, out = self.guard(f"{tip}..{tip2}")
        self.assertEqual((code, "WARNING" in out), (0, False), out)

    # ---- fail open
    def test_fail_open_outside_a_repo_and_on_a_broken_repo(self):
        nowhere = self.tmp / "plain"
        nowhere.mkdir()
        code, out = self.guard("", cwd=nowhere)
        self.assertEqual(code, 0, out)
        self.assertIn("WARNING internal error, push ALLOWED UNCHECKED", out)
        base = self.git("rev-parse", "HEAD")
        tip = self.commit("other", {"a.txt": "a2\n"})
        blob = self.git("rev-parse", "HEAD:a.txt")
        (self.repo / ".git/objects" / blob[:2] / blob[2:]).unlink()
        tree = self.git("rev-parse", "HEAD^{tree}")
        (self.repo / ".git/objects" / tree[:2] / tree[2:]).unlink()
        code, out = self.guard(f"{base}..{tip}")
        self.assertEqual(code, 0, out)
        self.assertIn("WARNING internal error", out)

    # ---- hook mode
    def test_pre_push_mode_only_guards_main_on_jane_hegemon(self):
        old = self.git("rev-parse", "HEAD")
        base = self.commit("other: a2", {"a.txt": "a2\n"})
        bad = self.commit("stale", {}, tree_from=old)
        line = f"HEAD {bad} refs/heads/main {base}\n"
        url = "https://github.com/couplet-physical-ai/jane-hegemon.git"
        self.assertEqual(self.guard("", args=("--pre-push", "origin", url), stdin=line)[0], 1)
        self.assertEqual(self.guard("", args=("--pre-push", "origin", "git@github.com:x/other.git"),
                                    stdin=line)[0], 0)
        self.assertEqual(self.guard("", args=("--pre-push", "origin", url),
                                    stdin=f"HEAD {bad} refs/heads/topic {base}\n")[0], 0)
        code, out = self.guard("", args=("--pre-push", "origin", url), stdin=line,
                               env={"JH_DRIVER_CHECKOUT": str(self.repo)})
        self.assertEqual(code, 0, out)
        self.assertIn("warn-only", out)


    # ---- push lock (fails closed; nothing but removing the line lifts it)
    def lock(self, body: str) -> dict:
        f = self.tmp / "PUSH-LOCK"
        f.write_text("# Hegemon's push lock\n# comment\n" + body)
        return {"JH_PUSH_LOCK": str(f)}

    def test_lock_refuses_a_touched_path_and_nothing_lifts_it(self):
        self.commit("add the driver", {"scripts/lineages.py": "x = 1\n"})
        base = self.git("rev-parse", "HEAD")
        env = self.lock("scripts/lineages.py   # restarts the running driver\n")
        tip = self.commit("touch the driver", {"scripts/lineages.py": "x = 2\n"})
        code, out = self.guard(f"{base}..{tip}", env=env)
        self.assertEqual(code, 1, out)
        self.assertIn(f"push-guard: REFUSED by the push lock ({env['JH_PUSH_LOCK']}): scripts/lineages.py in "
                      f"{tip[:10]} touch the driver: restarts the running driver. {LOCK_MSG}", out)
        code, out = self.guard(f"{base}..{tip}", env={**env, "JH_PUSH_GUARD_ALLOW": "operator ruling"})
        self.assertEqual(code, 1, out)
        self.assertNotIn("ALLOWED", out)
        tip2 = self.commit("touch again\n\nPush-guard: allow it is fine", {"scripts/lineages.py": "x = 3\n"})
        code, out = self.guard(f"{tip}..{tip2}", env=env)
        self.assertEqual(code, 1, out)
        self.assertNotIn("allowed:", out)
        # the hook path, on main and on any other ref, warn-only checkouts included
        url = "https://github.com/couplet-physical-ai/jane-hegemon.git"
        for ref in ("refs/heads/main", "refs/heads/probe"):
            code, out = self.guard("", args=("--pre-push", "origin", url), stdin=f"HEAD {tip2} {ref} {base}\n",
                                   env={**env, "JH_DRIVER_CHECKOUT": str(self.repo)})
            self.assertEqual(code, 1, out)
            self.assertIn(LOCK_MSG, out)
        code, out = self.guard("", args=("--pre-push", "origin", url), stdin=f"HEAD {tip2} refs/heads/new {'0' * 40}\n",
                               env=env)
        self.assertEqual(code, 1, out)  # a new branch: every commit on no remote-tracking ref

    def test_lock_touch_and_revert_in_one_range_refused(self):
        self.commit("add the driver", {"scripts/lineages.py": "x = 1\n"})
        base = self.git("rev-parse", "HEAD")
        self.commit("touch", {"scripts/lineages.py": "x = 2\n"})
        tip = self.commit("untouch", {"scripts/lineages.py": "x = 1\n", "mine.txt": "m\n"})
        self.assertEqual(self.git("diff", "--name-only", f"{base}...{tip}"), "mine.txt")
        code, out = self.guard(f"{base}..{tip}", env=self.lock("scripts/lineages.py # locked\n"))
        self.assertEqual(code, 1, out)
        self.assertIn("scripts/lineages.py in", out)

    def test_lock_merged_in_commit_refused(self):
        self.commit("add the driver", {"scripts/lineages.py": "x = 1\n"})
        base = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "side")
        side = self.commit("side: touch the driver", {"scripts/lineages.py": "x = 2\n"})
        self.git("checkout", "-q", "main")
        self.commit("main: mine", {"mine.txt": "m\n"})
        self.git("merge", "-q", "--no-ff", "-m", "merge side", "side")
        tip = self.git("rev-parse", "HEAD")
        code, out = self.guard(f"{base}..{tip}", env=self.lock("scripts/lineages.py # locked\n"))
        self.assertEqual(code, 1, out)
        self.assertIn(f"scripts/lineages.py in {side[:10]}", out)

    def test_lock_glob_lines(self):
        base = self.git("rev-parse", "HEAD")
        tip = self.commit("pack", {"pack/a/b/c.json": "{}\n", "stage/x.py": "x\n"})
        code, out = self.guard(f"{base}..{tip}", env=self.lock("pack/** # frozen pack\n"))
        self.assertEqual(code, 1, out)
        self.assertIn("pack/a/b/c.json in", out)
        self.assertIn(": frozen pack. ", out)
        code, out = self.guard(f"{base}..{tip}", env=self.lock("stage/*.py # stage\n"))
        self.assertEqual(code, 1, out)
        self.assertIn("stage/x.py in", out)
        code, out = self.guard(f"{base}..{tip}", env=self.lock("*.py # top-level only\nstag # not a prefix\n"))
        self.assertEqual(code, 0, out)

    def test_lock_rename_onto_and_away_refused(self):
        self.commit("add", {"scripts/lineages.py": "x = 1\n" * 20, "other.py": "y = 1\n" * 20})
        base = self.git("rev-parse", "HEAD")
        env = self.lock("scripts/lineages.py # locked\n")
        self.git("mv", "scripts/lineages.py", "scripts/old_lineages.py")
        away = self.commit("rename away", {})
        code, out = self.guard(f"{base}..{away}", env=env)
        self.assertEqual(code, 1, out)
        self.assertIn("scripts/lineages.py in", out)
        self.git("mv", "other.py", "scripts/lineages.py")
        onto = self.commit("rename onto", {})
        code, out = self.guard(f"{away}..{onto}", env=env)
        self.assertEqual(code, 1, out)
        self.assertIn("scripts/lineages.py in", out)

    def test_lock_unlocked_path_and_empty_or_absent_lock_as_before(self):
        old = self.git("rev-parse", "HEAD")
        base = self.commit("other: a2", {"a.txt": "a2\n"})
        ok = self.commit("mine", {"mine.txt": "m\n"})
        for env in (self.lock("scripts/lineages.py # locked\n"), self.lock(""), {}):
            self.assertEqual(self.guard(f"{base}..{ok}", env=env), (0, "push-guard: ok\n"))
        bad = self.commit("stale", {}, tree_from=old)
        code, out = self.guard(f"{ok}..{bad}", env=self.lock("scripts/lineages.py # locked\n"))
        self.assertEqual(code, 1, out)
        self.assertIn("REJECTED", out)
        self.assertNotIn("push lock", out)

    def test_lock_unreadable_or_unparsable_fails_closed(self):
        base = self.git("rev-parse", "HEAD")
        tip = self.commit("mine", {"mine.txt": "m\n"})
        d = self.tmp / "lockdir"
        d.mkdir()
        code, out = self.guard(f"{base}..{tip}", env={"JH_PUSH_LOCK": str(d)})  # exists, cannot be read
        self.assertEqual(code, 1, out)
        self.assertIn("the lock file exists but cannot read it", out)
        code, out = self.guard(f"{base}..{tip}", env=self.lock("two words # bad\n"))
        self.assertEqual(code, 1, out)
        self.assertIn("cannot parse line", out)
        bad = self.tmp / "bin-lock"
        bad.write_bytes(b"scripts/\xff.py # x\n")
        self.assertEqual(self.guard(f"{base}..{tip}", env={"JH_PUSH_LOCK": str(bad)})[0], 1)
        # a git error while listing the range with a lock in force: refused (the rest of the guard fails open)
        code, out = self.guard("", cwd=self.tmp, env=self.lock("scripts/lineages.py # locked\n"))
        self.assertEqual(code, 1, out)
        self.assertIn("cannot list the pushed paths", out)


if __name__ == "__main__":
    unittest.main()
