#!/usr/bin/env bash
# Install the jane-hegemon pre-push guard (scripts/githooks/pre-push) into every git dir that pushes to
# couplet-physical-ai/jane-hegemon on this host. Idempotent. Worktrees share their main checkout's hooks dir, so the
# ~/src/jane-hegemon common dir covers every `git worktree add` worktree, now and future; separate clones
# (the driver checkout, any clone under /data/jane-hegemon/wt) get their own copy.
# Usage: bash scripts/install-hooks.sh [extra repo dirs...]
set -uo pipefail
export GIT_TERMINAL_PROMPT=0
SRC="$(cd "$(dirname "$0")" && pwd)/githooks/pre-push"
JH_ROOT=${JH_ROOT:-/data/jane-hegemon}
declare -A seen
for d in "${JH_LIVE_CHECKOUT:-$HOME/src/jane-hegemon}" "$JH_ROOT/driver-checkout" "$JH_ROOT"/wt/* "$@"; do
  [ -d "$d" ] || continue
  url=$(timeout 5 git -C "$d" remote get-url origin 2>/dev/null) || continue
  case "$url" in *jane-hegemon|*jane-hegemon.git|*jane-hegemon/) ;; *) continue ;; esac
  common=$(timeout 5 git -C "$d" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || continue
  hp=$(timeout 5 git -C "$d" config --get core.hooksPath 2>/dev/null)
  if [ -n "$hp" ]; then
    case "$hp" in /*) dir=$hp ;; *) dir="$(timeout 5 git -C "$d" rev-parse --show-toplevel)/$hp" ;; esac
  else
    dir="$common/hooks"
  fi
  [ -n "${seen[$dir]:-}" ] && continue
  seen[$dir]=1
  mkdir -p "$dir"
  dst="$dir/pre-push"
  if [ -f "$dst" ] && cmp -s "$SRC" "$dst"; then
    echo "ok        $dst"
  elif [ -f "$dst" ] && ! grep -q "jane-hegemon pre-push guard" "$dst"; then
    echo "SKIPPED   $dst: a different pre-push hook is there (merge by hand)" >&2
  else
    cp "$SRC" "$dst.tmp.$$" && chmod +x "$dst.tmp.$$" && mv -f "$dst.tmp.$$" "$dst" && echo "installed $dst"
  fi
done
