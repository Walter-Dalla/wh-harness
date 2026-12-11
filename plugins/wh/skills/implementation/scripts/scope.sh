#!/usr/bin/env bash
# Checks that a /wh:implementation lane only changed the files it owns.
# Usage: scope.sh <lane file> <base> [<ref>=HEAD]
#        scope.sh --classify <lane file> <base> [<ref>=HEAD]
# Reads from the lane header the lines that start with "Owns:", "May touch" or "Union:" (paths or globs in backticks;
# `*` crosses folders); a label inside other prose (`Context:`, `Pair:`, a note) grants no scope.
# "Union:" are the profile's union files (§ Union files), which every lane may append to.
# Output: one line per file outside the scope ("OUTSIDE: …", exit 1) and the "May touch" ones ("WARNING expected: …").
# An OUTSIDE file the lane file cites in backticks below the header (an item, a note) says so:
# "OUTSIDE: <file> (cited below the header: move it to the May touch line)".
# --classify: one line per changed file, "OWN: …", "UNION: …", "MAY: …" or "OUTSIDE: …" (same precedence), exit 0.
set -u
# mapfile needs bash 4 (macOS ships 3.2).
[ "${BASH_VERSINFO[0]}" -ge 4 ] || { echo "SCOPE FAILED: bash 4 or newer needed (this is $BASH_VERSION)"; exit 2; }
classify=0
if [ "${1:-}" = --classify ]; then classify=1; shift; fi
lane=${1:?lane file}; base=${2:?base}; ref=${3:-HEAD}
[ -r "$lane" ] || { echo "SCOPE FAILED: lane file unreadable: $lane"; exit 2; }

# lane_head, globs and matches: the lane-header functions shared with plan_lint.sh.
# shellcheck source=lane_scope_lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lane_scope_lib.sh"
lane_head "$lane"
mapfile -t own < <(globs '^Owns:' 's/(May touch|Union:).*//')
mapfile -t may < <(globs 'May touch' 's/.*May touch[^`]*//; s/Union:.*//')
mapfile -t union < <(globs 'Union:' 's/.*Union://')
[ ${#own[@]} -gt 0 ] || { echo "SCOPE FAILED: no path in backticks on the 'Owns:' line of $lane"; exit 2; }

# quotepath=off: a name with accents comes out as is, not escaped in quotes.
changed() { git -c core.quotepath=off diff --name-only "$base...$ref"; }

if [ $classify -eq 1 ]; then
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    if matches "$f" "${own[@]}"; then echo "OWN: $f"
    elif [ ${#union[@]} -gt 0 ] && matches "$f" "${union[@]}"; then echo "UNION: $f"
    elif [ ${#may[@]} -gt 0 ] && matches "$f" "${may[@]}"; then echo "MAY: $f"
    else echo "OUTSIDE: $f"
    fi
  done < <(changed)
  exit 0
fi

# Every path in backticks below the header (from the first "## " line on): an OUTSIDE file cited there belongs on
# the May touch line.
mapfile -t cited < <(sed -n '/^## /,$p' "$lane" | grep -o '`[^`]*`' | tr -d '`' | sed 's|/$|/*|')

out=0
while IFS= read -r f; do
  [ -n "$f" ] || continue
  if matches "$f" "${own[@]}"; then continue
  elif [ ${#union[@]} -gt 0 ] && matches "$f" "${union[@]}"; then continue
  elif [ ${#may[@]} -gt 0 ] && matches "$f" "${may[@]}"; then echo "WARNING expected: $f"
  elif [ ${#cited[@]} -gt 0 ] && matches "$f" "${cited[@]}"; then
    echo "OUTSIDE: $f (cited below the header: move it to the May touch line)"; out=1
  else echo "OUTSIDE: $f"; out=1
  fi
done < <(changed)

[ $out -eq 0 ] && echo "SCOPE OK: $(changed | wc -l) files inside the lane"
exit $out
