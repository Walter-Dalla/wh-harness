#!/usr/bin/env bash
# State of a plan that /wh:plan consolidated, so a later /wh:implementation starts from it. Deterministic.
#
#   plan_state.sh clear <root> <slug>                 PLAN CLEARED: <n> file(s)
#   plan_state.sh mark  <root> <slug> <pending.md>…   SUPERSEDED=<slug>…, the marker's lines, PLAN MARKED
#   plan_state.sh check <root> <slug>                 PLAN FRESH: … (exit 0) | EDITED=/MOVED= lines, PLAN STALE: … (exit 3)
#
# The marker is <root>/.impl/<slug>/consolidated (`KEY=VALUE`: SLUG, DATE, MAIN, BASE, PENDING_DIR, PENDING), written
# when ANALYSIS.md and PLAN.md are done; intake.sh reads it (`INTAKE=plan`). MAIN and BASE come from .impl/<slug>/env.
# clear: removes what an earlier consolidation of the same slug left (the marker, every *.md at the top of the folder
#   but BOARD.md), so the new plan never mixes with the old one.
# mark: every pending file must exist, all in one folder; another plan's marker that lists one of them is removed
#   (`SUPERSEDED=<its slug>`: a pending file belongs to one plan).
# check: stale when a pending file is newer than the marker (`EDITED=<path>`), when the base is unknown to the clone,
#   or when <MAIN> moved since BASE and changed a file the plan's .md files name (`MOVED=<path>`).
# Exit 1 with `PLAN_STATE FAILED: <reason>` on a missing folder, file or marker; exit 2 on a bad call.
set -u

fail() { echo "PLAN_STATE FAILED: $*"; exit 1; }
usage() { echo "PLAN_STATE FAILED: usage: plan_state.sh clear|check <root> <slug> | plan_state.sh mark <root> <slug> <pending.md>…"; exit 2; }

[ $# -ge 3 ] || usage
cmd=$1
[ -d "$2" ] || usage
root=$(cd "$2" && pwd -P) || usage
slug=$3
shift 3
case $slug in *[!a-z0-9-]*|'') fail "slug '$slug' is not kebab-case" ;; esac
impl=$root/.impl/$slug
marker=$impl/consolidated
[ -d "$impl" ] || fail "no folder $impl"

value() { sed -n "s/^$1=//p" "$2" | head -n 1; }

case $cmd in
  clear)
    [ $# -eq 0 ] || usage
    n=0
    for f in "$marker" "$impl"/*.md; do
      [ -f "$f" ] || continue
      [ "${f##*/}" = BOARD.md ] && continue
      rm -f "$f" && n=$((n + 1))
    done
    echo "PLAN CLEARED: $n file(s)"
    ;;

  mark)
    [ $# -ge 1 ] || usage
    for f in ANALYSIS.md PLAN.md env; do [ -f "$impl/$f" ] || fail "no $impl/$f (the plan is not written yet)"; done
    main=$(value MAIN "$impl/env"); base=$(value BASE "$impl/env")
    [ -n "$main" ] && [ -n "$base" ] || fail "$impl/env has no MAIN= or BASE="
    paths=(); dir=
    for p in "$@"; do
      [ -f "$p" ] || fail "no pending file $p"
      parent=$(cd "$(dirname "$p")" && pwd -P) || fail "cannot enter the folder of $p"
      [ -z "$dir" ] && dir=$parent
      [ "$parent" = "$dir" ] || fail "pending files in two folders ($dir, $parent)"
      paths+=("$parent/$(basename "$p")")
    done
    pending=$(printf '%s\n' "${paths[@]}" | LC_ALL=C sort -u | tr '\n' ' ')
    pending=${pending% }
    read -r -a list <<< "$pending"
    for m in "$root"/.impl/*/consolidated; do
      [ -f "$m" ] || continue
      [ "$m" = "$marker" ] && continue
      read -r -a theirs <<< "$(value PENDING "$m")"
      shared=0
      for a in "${list[@]}"; do
        for b in "${theirs[@]}"; do [ "$a" = "$b" ] && shared=1; done
      done
      if [ "$shared" = 1 ]; then
        rm -f "$m"
        old=${m%/consolidated}
        echo "SUPERSEDED=${old##*/}"
      fi
    done
    {
      echo "SLUG=$slug"
      echo "DATE=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
      echo "MAIN=$main"
      echo "BASE=$base"
      echo "PENDING_DIR=$dir"
      echo "PENDING=$pending"
    } > "$marker" || fail "cannot write $marker"
    cat "$marker"
    echo "PLAN MARKED"
    ;;

  check)
    [ $# -eq 0 ] || usage
    [ -f "$marker" ] || fail "no $marker (this slug was not consolidated)"
    [ -f "$impl/PLAN.md" ] || fail "no $impl/PLAN.md"
    main=$(value MAIN "$marker"); base=$(value BASE "$marker")
    read -r -a list <<< "$(value PENDING "$marker")"
    edited=0
    for f in "${list[@]}"; do
      if [ "$f" -nt "$marker" ]; then echo "EDITED=$f"; edited=$((edited + 1)); fi
    done
    tip=$(git -C "$root" rev-parse --verify --quiet "$main^{commit}") || fail "no branch $main in $root"
    short=${base:0:7}
    if ! git -C "$root" cat-file -e "$base^{commit}" 2>/dev/null; then
      echo "PLAN STALE: base $short is not in this clone"
      exit 3
    fi
    moved=0; commits=0
    if [ "$base" != "$tip" ]; then
      commits=$(git -C "$root" rev-list --count "$base..$tip")
      docs=()
      for f in "$impl"/*.md; do
        [ -f "$f" ] && [ "${f##*/}" != BOARD.md ] && docs+=("$f")
      done
      while IFS= read -r f; do
        [ -n "$f" ] || continue
        if grep -qF -- "$f" "${docs[@]}"; then echo "MOVED=$f"; moved=$((moved + 1)); fi
      done < <(git -C "$root" diff --no-renames --name-only "$base" "$tip")
    fi
    if [ "$edited" -gt 0 ] || [ "$moved" -gt 0 ]; then
      echo "PLAN STALE: $edited pending file(s) edited after the plan, $moved file(s) the plan names changed on $main since $short"
      exit 3
    fi
    if [ "$commits" -gt 0 ]; then
      echo "PLAN FRESH: $main moved $commits commit(s) since $short, none on a file the plan names"
    else
      echo "PLAN FRESH: base $short"
    fi
    ;;

  *) usage ;;
esac
