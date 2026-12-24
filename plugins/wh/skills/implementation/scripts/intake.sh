#!/usr/bin/env bash
# Intake of /wh:implementation, deterministic: decides between a pending-file intake and a raw-text intake,
# resolves the pending files and the slug, or gives the next free pending id. `KEY=VALUE` lines on stdout.
#
#   intake.sh <root> [--dir <folder>] [--no-plan] [<P-NNN | path.md | text>…]
#                                             PENDING_DIR=, INTAKE=file|raw|plan, PENDING=, SLUG=, [BLOCKED=,] [LARGE=,] INTAKE OK
#   intake.sh <root> [--dir <folder>] --next   P-NNN (highest id in the folder, its done/ or the git history + 1)
#
# Pending folder: <root>/pending/, always; `--dir <folder>` (relative to <root>, or absolute) redirects this call to a
# folder the owner named, which must exist. pending/ is created when missing, is local to the clone and never
# committed: when git does not ignore it yet, it goes in .git/info/exclude (the line in .gitignore is the repo's:
# /wh:adopt adds it). Landed files move to the done/ subfolder. With no argument, every P-*.md whose first 10
# lines hold the line `status: open` and no line `blocked: <text>` (an optional front matter field: the item waits on
# something only the owner gives); those blocked files are listed apart, after SLUG=, as one line
# `BLOCKED=<paths, space separated>` (no line when there is none), and every open file blocked = `INTAKE FAILED: no
# open pending file in <dir> that is not blocked`. A file named by id or path is taken even when blocked, with no
# BLOCKED= line; plans are judged as below, blocked or not. Every token resolved (an id with exactly one
# P-NNN-*.md, or a .md inside the folder) = file intake; any other token = raw intake (the owner describing an item), the resolved files listed as
# merge targets. Arguments that only say "all" (`all`, `todas as pendências`, `every open item`) = no argument.
# A plan /wh:plan already consolidated (<root>/.impl/<slug>/consolidated, written by plan_state.sh, beside a PLAN.md)
# counts while every pending file it lists is still an open file of the folder. A file intake that such a plan
# covers is `INTAKE=plan`: SLUG= and PENDING= are the plan's, plus UNPLANNED= (open files no plan covers) and
# OTHER_PLANS= (the other plans, oldest first). With no argument the oldest plan wins; with ids or paths, only the
# plan that lists exactly those files. `--no-plan` (the call of /wh:plan itself) ignores every plan.
# A no-argument call whose intake stays `file` and takes more than $large files prints `LARGE=<count>` (the files
# taken, the blocked ones apart) right before INTAKE OK; PENDING= still lists every file.
set -u

large=15

fail() { echo "INTAKE FAILED: $*"; exit 1; }
# The lowercase expansion below needs bash 4 (macOS ships 3.2).
[ "${BASH_VERSINFO[0]}" -ge 4 ] || fail "bash 4 or newer needed (this is $BASH_VERSION)"
usage() { echo "INTAKE FAILED: usage: intake.sh <root> [--dir <folder>] [--no-plan] [<P-NNN | path.md | text>…] | intake.sh <root> [--dir <folder>] --next"; exit 2; }
is_open() { [ -f "$1" ] && head -n 10 "$1" | grep -qE '^status:[[:space:]]*open[[:space:]]*$'; }
is_blocked() { head -n 10 "$1" | grep -qE '^blocked:[[:space:]]*[^[:space:]]'; }

[ $# -ge 1 ] || usage
[ -d "$1" ] || usage
root=$(cd "$1" && pwd -P) || usage
shift

if [ "${1:-}" = --dir ]; then
  [ $# -ge 2 ] || usage
  case $2 in /*) dir=$2 ;; *) dir=$root/$2 ;; esac
  [ -d "$dir" ] || fail "no folder $dir (--dir)"
  dir=$(cd "$dir" && pwd -P) || fail "cannot enter $dir"
  shift 2
else
  dir=$root/pending
  mkdir -p "$dir" || fail "cannot create $dir"
  git -C "$root" check-ignore -q pending 2>/dev/null
  if [ $? -eq 1 ]; then
    exclude=$(git -C "$root" rev-parse --git-path info/exclude 2>/dev/null) && {
      case $exclude in /*) ;; *) exclude=$root/$exclude ;; esac
      mkdir -p "$(dirname "$exclude")" && echo '/pending/' >> "$exclude"
    }
  fi
fi

use_plan=1
if [ "${1:-}" = --no-plan ]; then use_plan=0; shift; fi

if [ $# -eq 1 ] && [ "$1" = --next ]; then
  high=0
  for f in "$dir"/P-[0-9][0-9][0-9]*.md "$dir"/done/P-[0-9][0-9][0-9]*.md; do
    [ -e "$f" ] || continue
    n=${f##*/P-}; n=${n:0:3}
    [ $((10#$n)) -gt "$high" ] && high=$((10#$n))
  done
  # Every pending file git ever saw counts too (a folder that was tracked before it became local), so an id
  # is never reused. Outside a git work tree, or with git failing or absent, only the folder counts.
  while IFS= read -r p; do
    p=${p##*/}
    [[ $p == P-[0-9][0-9][0-9]*.md ]] || continue
    n=${p:2:3}
    [ $((10#$n)) -gt "$high" ] && high=$((10#$n))
  done < <(git -C "$root" log --all --diff-filter=A --name-only --format= -- ':(glob)**/P-[0-9][0-9][0-9]*.md' 2>/dev/null)
  printf 'P-%03d\n' $((high + 1))
  exit 0
fi

# The owner asking for everything in words: an "all" word, alone or with filler words, is the no-argument call.
if [ $# -gt 0 ]; then
  all=0; other=0
  for tok in "$@"; do
    word=${tok,,}
    while [[ $word == *[,\;:.!?\)] ]]; do word=${word%?}; done; word=${word#(}
    case $word in
      all|every|everything|todas|todos|tudo) all=1 ;;
      the|open|pending|item|items|file|files|as|os|pendências|pendencias|pendentes|abertas|abertos|itens|arquivos) ;;
      *) other=1 ;;
    esac
  done
  if [ "$all" = 1 ] && [ "$other" = 0 ]; then set --; fi
fi

found=(); blocked=()
intake='file'
named=$#
if [ $# -eq 0 ]; then
  for f in "$dir"/P-*.md; do
    is_open "$f" || continue
    if is_blocked "$f"; then blocked+=("$f"); else found+=("$f"); fi
  done
  [ ${#found[@]} -gt 0 ] || [ ${#blocked[@]} -eq 0 ] || fail "no open pending file in $dir that is not blocked"
  [ ${#found[@]} -gt 0 ] || fail "no open pending file in $dir"
else
  for tok in "$@"; do
    hit=
    while [[ $tok == *[,\;:.!?\)] ]]; do tok=${tok%?}; done; tok=${tok#(}
    if [[ $tok =~ ^P-[0-9]{3}$ ]]; then
      matches=()
      for f in "$dir/$tok"-*.md; do [ -f "$f" ] && matches+=("$f"); done
      [ ${#matches[@]} -eq 1 ] && hit=${matches[0]}
    elif [[ $tok == *.md ]]; then
      case $tok in /*) path=$tok ;; *) path=$root/$tok ;; esac
      if [ -f "$path" ]; then
        parent=$(cd "$(dirname "$path")" && pwd -P)
        [ "$parent" = "$dir" ] && hit=$dir/$(basename "$path")
      fi
    fi
    if [ -n "$hit" ]; then found+=("$hit"); else intake=raw; fi
  done
fi

pending=
if [ ${#found[@]} -gt 0 ]; then
  pending=$(printf '%s\n' "${found[@]}" | LC_ALL=C sort -u | tr '\n' ' ')
  pending=${pending% }
fi
read -r -a list <<< "$pending"

slug=—
if [ "$intake" = file ]; then
  if [ ${#list[@]} -eq 1 ]; then
    slug=$(basename "${list[0]}" .md); slug=${slug#P-[0-9][0-9][0-9]-}
  else
    first=$(basename "${list[0]}"); last=$(basename "${list[${#list[@]} - 1]}")
    slug=pending-${first:2:3}-${last:2:3}
  fi
fi

# Consolidated plans that still stand, oldest first, as "<date> <slug>" lines.
unplanned=; others=
if [ "$intake" = file ] && [ "$use_plan" = 1 ]; then
  plans=
  for m in "$root"/.impl/*/consolidated; do
    [ -f "$m" ] && [ -f "${m%/*}/PLAN.md" ] || continue
    read -r -a theirs <<< "$(sed -n 's/^PENDING=//p' "$m" | head -n 1)"
    ok=${#theirs[@]}
    for f in "${theirs[@]}"; do
      { [ "${f%/*}" = "$dir" ] && is_open "$f"; } || ok=0
    done
    [ "$ok" -gt 0 ] || continue
    date=$(sed -n 's/^DATE=//p' "$m" | head -n 1)
    plans+="${date:-0} $(basename "${m%/*}")"$'\n'
  done
  chosen=; covered=' '
  while read -r _ name; do
    [ -n "$name" ] || continue
    files=$(sed -n 's/^PENDING=//p' "$root/.impl/$name/consolidated" | head -n 1 | tr ' ' '\n' | LC_ALL=C sort -u | tr '\n' ' ')
    files=${files% }
    covered+="$files "
    if [ -z "$chosen" ] && { [ "$named" -eq 0 ] || [ "$files" = "$pending" ]; }; then
      chosen=$name; plan_pending=$files
    else
      others+="$name "
    fi
  done < <(printf '%s' "$plans" | LC_ALL=C sort)
  if [ -n "$chosen" ]; then
    if [ "$named" -eq 0 ]; then
      for f in "${list[@]}"; do
        case $covered in *" $f "*) ;; *) unplanned+="$f " ;; esac
      done
    fi
    intake=plan; slug=$chosen; pending=$plan_pending
  else
    others=
  fi
fi

echo "PENDING_DIR=$dir"
echo "INTAKE=$intake"
echo "PENDING=$pending"
echo "SLUG=$slug"
if [ ${#blocked[@]} -gt 0 ]; then
  echo "BLOCKED=$(printf '%s\n' "${blocked[@]}" | LC_ALL=C sort -u | tr '\n' ' ' | sed 's/ $//')"
fi
if [ "$intake" = plan ]; then
  echo "UNPLANNED=${unplanned% }"
  echo "OTHER_PLANS=${others% }"
fi
if [ "$named" -eq 0 ] && [ "$intake" = file ] && [ ${#list[@]} -gt "$large" ]; then
  echo "LARGE=${#list[@]}"
fi
echo "INTAKE OK"
