#!/bin/sh
# Run the e2e test files in parallel, one process each (own server, browser, temp folder and tmux socket).
# Usage: e2e/run.sh [test_x ...]   (default: every e2e/test_*.py); JOBS=6 sets how many run at once.
# Prints one line per file, and the whole output of a file that failed; exits 1 if any failed.
cd "$(dirname "$0")/.." || exit 1
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
mods=${*:-$(cd e2e && ls test_*.py | sed 's/\.py$//')}
start=$(date +%s)
printf '%s\n' $mods | sed 's/\.py$//; s#^e2e[./]##' | xargs -P "${JOBS:-6}" -I{} sh -c \
  'uv run -q --no-project --with playwright python -m unittest e2e.{} > "$1/{}.txt" 2>&1 && echo "ok   {}" || { echo "FAIL {}"; touch "$1/{}.failed"; }' _ "$out"
for f in "$out"/*.failed; do
  [ -e "$f" ] || continue
  printf '\n==== %s\n' "$(basename "$f" .failed)"; cat "${f%.failed}.txt"
done
echo "$(cat "$out"/*.txt | grep -c '^Ran ') files, $(grep -h '^Ran ' "$out"/*.txt | awk '{n+=$2} END {print n}') tests, $(( $(date +%s) - start ))s"
! ls "$out"/*.failed >/dev/null 2>&1
