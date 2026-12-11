# shellcheck shell=bash
# Lane-header functions shared by scope.sh and plan_lint.sh; sourced, never run. Defines no top-level code.
#   lane_head <file>        sets the variable `head` to the scope lines of the lane header (up to the first "## "
#                           line): only the lines that start with "Owns:", "May touch" or "Union:"
#   globs <line regex> <sed> prints the paths in backticks of the matching header lines, one per line
#   matches <file> <glob>…   exit 0 when the file matches one of the globs

# Only the lane header (before the first "## "), and of it only the lines that start with a scope label: prose in
# `Context:`, `Pair:` or a note line grants no scope. The three labels may share the `Owns:` line (LANES.md).
lane_head() { head=$(sed -n '1,/^## /p' "$1" | grep -E '^(Owns:|May touch|Union:)'); }

# A path ending in `/` means the whole folder.
globs() { grep -E "$1" <<< "$head" | sed -E "$2" | grep -o '`[^`]*`' | tr -d '`' | sed 's|/$|/*|'; }

# shellcheck disable=SC2053  # the right-hand side is a glob on purpose
# `X/**/*.cs` also matches `X/a.cs` (the `**/` accepts zero folders); Godot's `<file>.uid` follows the file's owner.
matches() {
  local f=$1; shift; local g
  for g in "$@"; do
    [[ $f == "$g" ]] && return 0  # literal: path with a glob character (`app/[id]/page.tsx`)
    [[ $f == $g ]] && return 0
    [[ $f == ${g//\*\*\//} ]] && return 0
    [[ $f == *.uid && ${f%.uid} == $g ]] && return 0
  done
  return 1
}
