# shellcheck shell=bash
# Lane-header functions shared by scope.sh, plan_lint.sh and lane_prompt.sh; sourced, never run. Defines no top-level
# code.
#   lane_head <file>        sets the variable `head` to the scope lines of the lane header (up to the first "## "
#                           line): only the lines that start with "Owns:", "May touch" or "Union:"
#   globs <line regex> <sed> prints the paths in backticks of the matching header lines, one per line
#   matches <file> <glob>…   exit 0 when the file matches one of the globs
#   lane_kind <file>        reads the first header line that starts with "Kind:" (case-sensitive) and sets
#                           `kind` to simple, complex or empty (`mechanical` reads as simple, `structural` as complex:
#                           older project profiles), `kind_reason` to the text after the value without its leading
#                           spaces, `·`, `-`, `:` and `—`, and `kind_raw` to `none` (no such line), `bad` (the value
#                           is not one of the four words, or a `|` follows it) or `ok`. The template line of LANES.md
#                           left unfilled is not valid: `simple|complex` is `bad`, the reason `<reason>` is empty

# Only the lane header (before the first "## "), and of it only the lines that start with a scope label: prose in
# `Context:`, `Pair:` or a note line grants no scope. The three labels may share the `Owns:` line (LANES.md).
lane_head() { head=$(sed -n '1,/^## /p' "$1" | grep -E '^(Owns:|May touch|Union:)'); }

# A path ending in `/` means the whole folder.
globs() { grep -E "$1" <<< "$head" | sed -E "$2" | grep -o '`[^`]*`' | tr -d '`' | sed 's|/$|/*|'; }

# shellcheck disable=SC2053  # the right-hand side is a glob on purpose
# `X/**/*.ext` also matches `X/a.ext` (the `**/` accepts zero folders).
matches() {
  local f=$1; shift; local g
  for g in "$@"; do
    [[ $f == "$g" ]] && return 0  # literal: path with a glob character (`app/[id]/page.tsx`)
    [[ $f == $g ]] && return 0
    [[ $f == ${g//\*\*\//} ]] && return 0
  done
  return 1
}

# shellcheck disable=SC2034  # the three variables are read by the scripts that source this file
lane_kind() {
  local line rest
  kind=; kind_reason=; kind_raw=none
  line=$(awk '/^## / { exit } /^Kind:/ { print; exit }' "$1")
  [ -n "$line" ] || return 0
  kind_raw=bad
  [[ $line =~ ^Kind:[[:space:]]*(simple|mechanical|complex|structural)([^[:alnum:]_].*)?$ ]] || return 0
  rest=${BASH_REMATCH[2]}
  case ${rest#"${rest%%[![:space:]]*}"} in '|'*) return 0 ;; esac  # the template's `simple|complex`
  kind_raw=ok
  case ${BASH_REMATCH[1]} in simple|mechanical) kind=simple ;; *) kind=complex ;; esac
  while :; do
    case $rest in
      [[:space:]]*|-*|:*) rest=${rest#?} ;;
      ·*) rest=${rest#·} ;;
      —*) rest=${rest#—} ;;
      *) break ;;
    esac
  done
  [ "${rest%"${rest##*[![:space:]]}"}" = '<reason>' ] || kind_reason=$rest
}
