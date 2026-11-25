# Pushing to main (workers)

About twenty workers push small commits straight to `main`. On Nov 23 at 21:12Z commit `0daceb2` was made from a
stale tree: a soft reset onto `origin/main` with an older working tree, then `git add -A`. It touched 399 files. It
deleted `scripts/era2_box.py` and the T912/T913 packages, took 50 lines out of `docs/decisions/index.md`, and put
kit files back to older versions. `45db384` repaired it a minute later. The push guard now rejects such a push.

## The recipe

From your own worktree (`/data/jane-hegemon/wt/<you>`; a detached HEAD is fine), commit your own files only
(`git add <paths>`), then run:

```
bash scripts/push.sh            # [expected exam digest] [exam name]; defaults d87bbb958f745d2d lineage-8
```

`push.sh` runs these steps in order:

1. `git fetch origin`, then `git rebase origin/main`. On a conflict it stops: resolve it, run `git rebase --continue`,
   and run `push.sh` again.
2. It prints `git diff --stat origin/main...HEAD`. That list must show only your files.
3. It runs the guard.
4. `git push origin HEAD:main`.
5. It fast-forwards the live checkout `~/src/jane-hegemon`.
6. It prints the frozen lineage's exam digest. It exits 3 if the digest moved; the push has happened by then, so tell
   Hegemon at once.

Exit codes: 0 pushed, 1 the guard rejected the push, 2 nothing was pushed (dirty tree, conflict, push failed),
3 the digest moved.

## What the guard rejects

`scripts/push_guard.py <remote>..<local>` (default `origin/main..HEAD`) checks each pushed commit against the
first-parent history of its parent. The look-back window is the last 300 commits, cut at 72 h. The guard rejects
(exit 1):

- **revert:** a file set back to a blob it had at an earlier ancestor, undoing a commit that is not in your push.
- **deletion:** a file deleted after another commit in the window added or changed it.
- **partial:** at least 5 lines, and at least 95 % of the lines a recent commit (one of the last 50) added to a file
  and that are still there, removed again. An edit that rewrites part of someone's lines passes.
- **stale-base:** the remote tip is not in your history. Fetch and rebase first.

It warns (but does not reject) when one commit touches more than 150 files outside `tasks/T*/`.

Some cases pass without any flag:

- reverting or deleting your own commits from the same push;
- renames;
- a **repair**: undoing a commit that itself reverted the file (restoring what a stale-tree commit clobbered, as
  `45db384` did).

Back-test: the guard flags `0daceb2` and passes `45db384`. Of the last 150 commits on main, it flags only `208aaa8`
(freeze.sh removing held-out task packages, which is intended).

## Intended reverts and deletions

Name the intent in the commit message, on a line of its own:

```
Push-guard: allow <reason>
```

That commit is exempt, and the guard prints the reason. For a one-off whole push, an operator can set
`JH_PUSH_GUARD_ALLOW="<reason>"` instead; that is printed too.

**The push lock** is checked first: a push (push.sh or the hook, to any ref) whose commits touch a path listed in the lock file is REFUSED (exit 1), and it fails closed (an unreadable lock file or a git error refuses).
Only Hegemon lifts it, by removing the line; no `Push-guard: allow` line, no `JH_PUSH_GUARD_ALLOW` and no warn-only checkout does.
The file is `$JH_ROOT/driver/PUSH-LOCK` (`/data/jane-hegemon/driver/PUSH-LOCK`; `JH_PUSH_LOCK=<file>` in tests): one `<path or glob>  # <reason>` per line.

## The hook

`scripts/install-hooks.sh` (idempotent) installs `scripts/githooks/pre-push` in two places:

- the shared `~/src/jane-hegemon/.git/hooks`, which reaches every `git worktree add` worktree under
  `/data/jane-hegemon/wt`, now and in the future;
- `/data/jane-hegemon/driver-checkout`, a separate clone.

The hook checks only pushes to `refs/heads/main` of the jane-hegemon remote. It runs the live checkout's guard, takes
about 0.1 s on a normal push, and **fails open**: a missing guard, an internal error or more than 20 s gives a
warning line and the push goes through.

Pushes from the live checkout and from the driver checkout are **warn-only**. Those are the lineage driver's ledger
and Vault-record commits and freeze.sh, and the guard must never block them.

**Never use `git push --no-verify`.** It skips the guard.

## Never

- `git push --no-verify`.
- `git reset` (soft or hard) onto a shared ref.
- `git add -A` in a tree you have not just rebased.
- A force-push.

## What it cannot catch

- A stale tree that only overwrites lines without restoring an old blob, and removes less than 95 % of any one
  recent commit's lines.
- Damage to files that changed more than 300 commits or 72 h ago.
- A push made with `--no-verify`, or from a clone without the hook. No CI step re-checks pushes yet.
