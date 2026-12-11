#!/usr/bin/env bash
# Checks the rule "Lanes of the same wave own disjoint files" (LANES.md §1) over the lane files of a plan.
#
#   plan_lint.sh <root> <slug>
#
# Lane file = a top-level <root>/.impl/<slug>/*.md whose first line has ` · wave W<n>`; lane = its name without `.md`.
# Per wave, per pair of lanes (by name), the candidates are the files `git ls-files` tracks in <root>, then every
# `Owns:` token of both lanes (paths in backticks, read by lane_scope_lib.sh like scope.sh does). A candidate is an
# overlap when it matches the `Owns:` of both lanes and not the `Union:` of both; `May touch` is never compared.
# An `Owns:` token with a glob character is listed only when the pair has no tracked file listed.
# Output: one `OVERLAP: W<n> · <laneA> · <laneB> · <path>` per overlap, tracked files first, at most 10 per pair and
# then `OVERLAP: W<n> · <laneA> · <laneB> · … <k> more`; last line `PLAN LINT FAILED: <n> overlap(s)` (exit 1) or
# `PLAN LINT OK: <l> lane(s) in <w> wave(s)` (exit 0). `PLAN_LINT FAILED: <reason>` (exit 2): bad call,
# <root>/.impl/<slug>/ missing, <root> not a git repository, a lane file with no path in backticks on its `Owns:` line.
# The exit never depends on a write succeeding (stdout closed or full).
# Known limit: two globs that only cross on files that do not exist yet, neither containing the other's text
# (`new/a*` and `new/*b`), are not seen.
# Cost: each pair of lanes of one wave walks every tracked file in bash, about 1.3 s per pair per 20,000 tracked files (measured 2026-12, 8 Owns paths per lane).
set -u
export LC_ALL=C
trap '' PIPE

say() { printf '%s\n' "$*" 2>/dev/null; return 0; }
fail() { say "PLAN_LINT FAILED: $*"; exit 2; }
# declare -A and mapfile need bash 4 (macOS ships 3.2).
[ "${BASH_VERSINFO[0]}" -ge 4 ] || fail "bash 4 or newer needed (this is $BASH_VERSION)"

[ $# -eq 2 ] && [ -n "$1" ] && [ -n "$2" ] || fail "usage: plan_lint.sh <root> <slug>"
root=$1; slug=$2
impl=$root/.impl/$slug
[ -d "$impl" ] || fail "$impl missing"
git -C "$root" rev-parse --git-dir >/dev/null 2>&1 || fail "$root is not a git repository"

# lane_head, globs and matches: the lane-header functions shared with scope.sh.
# shellcheck source=lane_scope_lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lane_scope_lib.sh"

lanes=(); declare -A wave_of=() own_of=() union_of=() waves=() seen=()
re=' · wave W([0-9]+)'
for f in "$impl"/*.md; do
  [ -f "$f" ] || continue
  first=$(sed -n 1p "$f")
  [[ $first =~ $re ]] || continue
  w=$((10#${BASH_REMATCH[1]}))
  lane=$(basename "$f" .md)
  lane_head "$f"
  own=$(globs '^Owns:' 's/(May touch|Union:).*//')
  [ -n "$own" ] || fail "no path in backticks on the 'Owns:' line of $f"
  lanes+=("$lane")
  wave_of[$lane]=$w
  waves[$w]=1
  own_of[$lane]=$own
  union_of[$lane]=$(globs 'Union:' 's/.*Union://')
done

mapfile -t tracked < <(git -C "$root" -c core.quotepath=off ls-files)

# Owned by both lanes of the pair (own_a, own_b) and not a union file of both (union_a, union_b).
overlap() {
  matches "$1" "${own_a[@]}" && matches "$1" "${own_b[@]}" || return 1
  [ ${#union_a[@]} -gt 0 ] && [ ${#union_b[@]} -gt 0 ] \
    && matches "$1" "${union_a[@]}" && matches "$1" "${union_b[@]}" && return 1
  return 0
}

total=0
for w in $(printf '%s\n' "${!waves[@]}" | sort -n); do
  for a in "${lanes[@]}"; do
    [ "${wave_of[$a]}" = "$w" ] || continue
    for b in "${lanes[@]}"; do
      [ "${wave_of[$b]}" = "$w" ] && [[ $a < $b ]] || continue
      mapfile -t own_a <<< "${own_of[$a]}"
      mapfile -t own_b <<< "${own_of[$b]}"
      union_a=(); union_b=()
      [ -z "${union_of[$a]}" ] || mapfile -t union_a <<< "${union_of[$a]}"
      [ -z "${union_of[$b]}" ] || mapfile -t union_b <<< "${union_of[$b]}"
      found=(); seen=()
      for c in "${tracked[@]}"; do
        [ -n "$c" ] || continue
        seen[$c]=1
        overlap "$c" && found+=("$c")
      done
      any_tracked=${#found[@]}
      for c in "${own_a[@]}" "${own_b[@]}"; do
        [ -n "$c" ] && [ -z "${seen[$c]:-}" ] || continue
        seen[$c]=1
        case $c in *[*?[]*) [ "$any_tracked" -eq 0 ] || continue ;; esac
        overlap "$c" && found+=("$c")
      done
      for ((i = 0; i < ${#found[@]} && i < 10; i++)); do
        say "OVERLAP: W$w · $a · $b · ${found[$i]}"
      done
      [ ${#found[@]} -le 10 ] || say "OVERLAP: W$w · $a · $b · … $((${#found[@]} - 10)) more"
      total=$((total + ${#found[@]}))
    done
  done
done

if [ "$total" -gt 0 ]; then
  say "PLAN LINT FAILED: $total overlap(s)"
  exit 1
fi
say "PLAN LINT OK: ${#lanes[@]} lane(s) in ${#waves[@]} wave(s)"
exit 0
