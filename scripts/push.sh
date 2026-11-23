#!/usr/bin/env bash
# The worker push recipe (docs/operations/pushing.md). From your own worktree, with your work committed:
#   bash scripts/push.sh [expected exam digest] [exam name]      # defaults: d87bbb958f745d2d lineage-8
# fetch -> rebase onto origin/main -> show what you push -> push guard -> push HEAD:main -> fast-forward the live
# checkout -> the frozen lineage's exam digest (exit 3 if it moved: the push happened, tell Hegemon now).
# Exit: 0 pushed, 1 guard rejected, 2 could not push (dirty tree, rebase conflict, push failed), 3 digest moved.
set -uo pipefail
EXPECT=${1:-d87bbb958f745d2d}
EXAM=${2:-lineage-8}
export GIT_TERMINAL_PROMPT=0
LIVE=${JH_LIVE_CHECKOUT:-$HOME/src/jane-hegemon}
die() { echo "push.sh: $1" >&2; exit "${2:-2}"; }

top=$(git rev-parse --show-toplevel 2>/dev/null) || die "not in a git checkout"
cd "$top" || die "cannot cd $top"
[ "$(realpath "$top")" = "$(realpath "$LIVE")" ] && die "this is the live checkout ($LIVE): work and push from your own worktree"
git diff --quiet && git diff --cached --quiet || die "uncommitted changes: commit only your own files (git add <paths>) first"

timeout 120 git fetch -q origin || die "git fetch origin failed"
if ! timeout 600 git rebase -q origin/main; then
  die "rebase onto origin/main hit a conflict. Resolve it (git status; edit; git add <file>; git rebase --continue) or git rebase --abort, then run push.sh again. Never resolve by taking your whole old tree."
fi
n=$(git rev-list --count origin/main..HEAD)
[ "$n" -eq 0 ] && { echo "push.sh: nothing to push (HEAD is on origin/main)"; exit 0; }
echo "== pushing $n commit(s); git diff --stat origin/main...HEAD (must list only YOUR files):"
git --no-pager diff --stat=120 origin/main...HEAD | tail -n 60

G="$top/scripts/push_guard.py"; [ -f "$G" ] || G="$LIVE/scripts/push_guard.py"
if [ -f "$G" ]; then
  timeout 30 python3 "$G" origin/main..HEAD
  rc=$?
  [ "$rc" -eq 1 ] && die "push guard rejected the push (see above). Nothing was pushed." 1
else
  echo "push.sh: WARNING no push_guard.py found: not checked" >&2
fi

timeout 120 git push -q origin HEAD:main || die "git push failed (another push raced you? run push.sh again)"
echo "== pushed $(git rev-parse --short HEAD) to main"

for try in 1 2; do
  out=$( (cd "$LIVE" && timeout 60 git fetch -q origin && timeout 60 git merge -q --ff-only origin/main) 2>&1 ) && { echo "== live checkout at $(git -C "$LIVE" rev-parse --short HEAD)"; break; }
  if [ "$try" = 1 ] && echo "$out" | grep -q "index.lock"; then sleep 5; continue; fi
  echo "push.sh: WARNING live checkout fast-forward failed (pushed anyway): $out" >&2
  break
done

line=$(JH_EXAM="$top/pack/exams/$EXAM.json" timeout 120 node "$HOME/src/hegemon/core/cli.ts" domains --pack pack 2>&1 | head -1)
echo "== $EXAM: $line"
case "$line" in
  *"exam $EXPECT"*) exit 0 ;;
  *) die "$EXAM's exam digest is not $EXPECT after your push: tell Hegemon now (the push is done)" 3 ;;
esac
