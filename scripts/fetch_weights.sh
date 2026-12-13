#!/usr/bin/env bash
# Fetch the ResNet-18 ImageNet weights the r1 library's hand judge loads (torchvision IMAGENET1K_V1,
# resnet18-f37072fd.pth, BSD-3-Clause, from download.pytorch.org), check the pinned sha256, keep them in
# ${JH_CACHE:-~/.cache/jane-hegemon}, and link them where the lab tree's learning/novel/judges.py reads them
# (<lab>/learning/novel/models/). Idempotent; never committed.
#
#   scripts/fetch_weights.sh [LAB_DIR]        (LAB_DIR default: $JH_LAB_DIR, else ../jane-sim-lab next to this repo)
set -euo pipefail
NAME=resnet18-f37072fd.pth
URL=https://download.pytorch.org/models/$NAME
SHA=f37072fd47e89c5e827621c5baffa7500819f7896bbacec160b1a16c560e07ec
REPO=$(cd "$(dirname "$0")/.." && pwd)
LAB=${1:-${JH_LAB_DIR:-$REPO/../jane-sim-lab}}
CACHE=${JH_CACHE:-$HOME/.cache/jane-hegemon}
mkdir -p "$CACHE"
W=$CACHE/$NAME

ok() { [ -f "$1" ] && [ "$(sha256sum "$1" | cut -d' ' -f1)" = "$SHA" ]; }

if ok "$W"; then
  echo "weights: $W (cached, sha256 ok)"
else
  # a torch hub copy of the same file (torchvision downloads it there) saves the download
  HUB=${TORCH_HOME:-$HOME/.cache/torch}/hub/checkpoints/$NAME
  if ok "$HUB"; then
    cp "$HUB" "$W.tmp.$$" && mv "$W.tmp.$$" "$W"
    echo "weights: copied from $HUB"
  else
    echo "weights: downloading $URL"
    curl -fsSL --retry 3 --connect-timeout 20 --max-time 900 -o "$W.tmp.$$" "$URL"
    if ! ok "$W.tmp.$$"; then
      rm -f "$W.tmp.$$"; echo "weights: sha256 mismatch for $URL (want $SHA)" >&2; exit 1
    fi
    mv "$W.tmp.$$" "$W"
    echo "weights: $W (sha256 ok)"
  fi
fi

if [ -d "$LAB/learning/novel" ]; then
  mkdir -p "$LAB/learning/novel/models"
  ln -sfn "$W" "$LAB/learning/novel/models/$NAME"
  echo "weights: linked into $LAB/learning/novel/models/$NAME"
  # keep the lab checkout clean: the link is ignored locally (.git/info/exclude), never committed there
  EXCL=""
  if [ "$(git -C "$LAB" rev-parse --show-toplevel 2>/dev/null)" = "$(cd "$LAB" && pwd -P)" ]; then
    EXCL=$(git -C "$LAB" rev-parse --git-path info/exclude)
  fi
  if [ -n "$EXCL" ]; then
    case "$EXCL" in /*) ;; *) EXCL=$LAB/$EXCL ;; esac
    mkdir -p "$(dirname "$EXCL")"
    grep -qxF "learning/novel/models/$NAME" "$EXCL" 2>/dev/null || echo "learning/novel/models/$NAME" >> "$EXCL"
  fi
else
  echo "weights: no lab tree at $LAB (learning/novel missing); pass it as the first argument to link the weights" >&2
  exit 1
fi
