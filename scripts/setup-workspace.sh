#!/usr/bin/env bash
# Lay the workspace the demo and the pack expect: this repo and its two siblings side by side, each at the commit
# pinned in scripts/workspace.lock, then fetch the ResNet-18 weights (scripts/fetch_weights.sh).
#
#   <ws>/jane-hegemon   this repo
#   <ws>/hegemon        the hegemon core (pack/pack.ts imports ../../hegemon/core)
#   <ws>/jane-sim-lab   the lab tree the episodes run (with its robots/vendor/openyam-bench submodule)
#
#   scripts/setup-workspace.sh            clone what is missing, move clean checkouts to their pins, fetch weights
#   scripts/setup-workspace.sh --no-fetch do not contact the remotes for checkouts that already exist
#
# Idempotent. A checkout with local changes is left as it is (said so). Never prompts (GIT_TERMINAL_PROMPT=0); every
# network step is bounded.
set -euo pipefail
export GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=/bin/true
REPO=$(cd "$(dirname "$0")/.." && pwd)
WS=$(dirname "$REPO")
LOCK=${JH_WORKSPACE_LOCK:-$REPO/scripts/workspace.lock}   # JH_WORKSPACE_LOCK: another lock (mirrors, tests)
FETCH=1
[ "${1:-}" = "--no-fetch" ] && FETCH=0

say() { echo "setup-workspace: $*"; }

checkout() {   # name url ref opts
  local name=$1 url=$2 ref=$3 opts=${4:-} dir=$WS/$1
  if [ ! -e "$dir" ]; then
    say "$name: cloning $url into $dir"
    timeout 900 git clone -q "$url" "$dir"
  elif ! git -C "$dir" rev-parse --git-dir >/dev/null 2>&1; then
    say "$name: $dir exists and is not a git checkout; left as it is"
    return 0
  elif [ "$FETCH" = 1 ]; then
    timeout 300 git -C "$dir" fetch -q --tags origin || say "$name: fetch failed; using what is local"
  fi
  if [ -n "$(git -C "$dir" status --porcelain --untracked-files=no)" ]; then
    say "$name: local changes in $dir; not moved (at $(git -C "$dir" rev-parse --short=12 HEAD))"
    return 0
  fi
  local want
  # a branch pin follows the remote branch (origin/<ref>); a sha or a tag is itself
  want=$(git -C "$dir" rev-parse -q --verify "origin/$ref^{commit}" 2>/dev/null \
         || git -C "$dir" rev-parse -q --verify "$ref^{commit}" 2>/dev/null) \
    || { say "$name: pinned ref $ref not found in $dir" >&2; exit 1; }
  if [ "$(git -C "$dir" rev-parse HEAD)" != "$want" ]; then
    git -C "$dir" -c advice.detachedHead=false checkout -q "$want"
    say "$name: checked out ${want:0:12} ($ref)"
  else
    say "$name: at ${want:0:12} ($ref), nothing to do"
  fi
  if [ "$opts" = recursive ]; then
    timeout 900 git -C "$dir" submodule update -q --init --recursive
    say "$name: submodules: $(git -C "$dir" submodule status --recursive | awk '{print $2 "@" substr($1, 1, 12)}' | tr '\n' ' ')"
  fi
  if [ -f "$dir/.gitattributes" ] && grep -q "filter=lfs" "$dir/.gitattributes"; then
    if command -v git-lfs >/dev/null 2>&1; then
      timeout 900 git -C "$dir" lfs pull -q && say "$name: git lfs pull done"
    else
      say "$name: uses Git LFS but git-lfs is not installed (apt-get -y install git-lfs); large assets stay pointers"
    fi
  fi
}

grep -v '^\s*#' "$LOCK" | while read -r name url ref opts; do
  [ -n "${name:-}" ] || continue
  checkout "$name" "$url" "$ref" "${opts:-}"
done

bash "$REPO/scripts/fetch_weights.sh" "$WS/jane-sim-lab"
say "workspace ready: $WS (run: python scripts/demo.py --offline --preset smoke)"
