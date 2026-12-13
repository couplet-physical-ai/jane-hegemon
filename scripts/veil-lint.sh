#!/usr/bin/env bash
# veil-lint: fail if any Jane-facing file carries the Veil's forbidden vocabulary.
#
#   scripts/veil-lint.sh [DIR]      check every file under DIR (default: jane/) and its path
#   scripts/veil-lint.sh --self-test  prove the lint still catches a planted leak and passes clean text
#
# Vocabulary: veil/vocabulary.txt (one ERE per line, case-insensitive). Exceptions: veil/allow.txt
# (<path prefix><TAB><phrase>; the phrase is blanked in matching files before the check).
# Exit 0 = clean, 1 = leak (each hit printed as path:line: word), 2 = usage or setup error.
# Needs only bash, GNU grep and sed. Runs in CI (.woodpecker/ci.yaml) on every PR and push.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
vocab="$root/veil/vocabulary.txt"
allow="$root/veil/allow.txt"

[ -f "$vocab" ] || { echo "veil-lint: missing $vocab" >&2; exit 2; }

if [ "${1:-}" = "--self-test" ]; then
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  printf 'Read the work order, then plan the shift.\n' > "$tmp/clean.md"
  if ! bash "$0" "$tmp" > /dev/null 2>&1; then echo "veil-lint self-test: clean text was flagged" >&2; exit 1; fi
  for word in 'the episode ends' 'seed 940001' 'in the Simulator' 'Isaac renders' 'the judge' 'a scored run' \
              'held-out set' 'the twin' 'withheld:T1.retry' 'sim_t'; do
    printf 'Line one.\nThen %s here.\n' "$word" > "$tmp/leak.md"
    if bash "$0" "$tmp" > /dev/null 2>&1; then echo "veil-lint self-test: missed a leak: $word" >&2; exit 1; fi
  done
  echo "veil-lint self-test: ok"
  exit 0
fi

target="${1:-$root/jane}"
[ -d "$target" ] || { echo "veil-lint: no such directory: $target" >&2; exit 2; }
target="$(cd "$target" && pwd)"

patterns="$(mktemp)"
trap 'rm -f "$patterns"' EXIT
grep -v -E '^[[:space:]]*(#|$)' "$vocab" > "$patterns"

hits=0
files=0
while IFS= read -r -d '' f; do
  files=$((files + 1))
  rel="${f#"$root"/}"
  text="$(cat "$f")"
  if [ -f "$allow" ]; then
    while IFS=$'\t' read -r prefix phrase; do
      case "$prefix" in ''|'#'*) continue ;; esac
      [ -n "${phrase:-}" ] || continue
      case "$rel" in
        "$prefix"*) text="$(printf '%s\n' "$text" | sed -E "s/${phrase}//Ig")" ;;
      esac
    done < "$allow"
  fi
  # the path below the checked directory is Jane-facing too (tool results show file names)
  name="${f#"$target"/}"
  if printf '%s\n' "$name" | grep -q -i -E -f "$patterns"; then
    echo "$rel: path: $(printf '%s\n' "$name" | grep -o -i -E -f "$patterns" | head -1)"
    hits=$((hits + 1))
  fi
  while IFS= read -r hit; do
    [ -n "$hit" ] || continue
    echo "$rel:${hit%%:*}: ${hit#*:}"
    hits=$((hits + 1))
  done < <(printf '%s\n' "$text" | grep -n -o -i -E -f "$patterns" || true)
done < <(find "$target" -type f -print0 | sort -z)

if [ "$hits" -gt 0 ]; then
  echo "veil-lint: $hits forbidden word(s) in $files file(s) under ${target#"$root"/} (veil/vocabulary.txt)" >&2
  exit 1
fi
echo "veil-lint: clean ($files file(s) under ${target#"$root"/})"
